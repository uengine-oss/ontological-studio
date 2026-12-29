//! Join pushdown — and aggregates over a pushed join — for tables of one Databricks server.
//!
//! supabase-wrappers plans one foreign table at a time, so a join of two Databricks tables used
//! to fetch both whole and join them in PostgreSQL (a 495k-row × 84k-row join was ~27 s of
//! transfer for a query the warehouse answers in ~2 s). PostgreSQL offers the join to the FDW
//! (`GetForeignJoinPaths`) whenever both sides live on the same foreign server and user mapping;
//! here we answer with one remote statement:
//!
//! ```text
//! SELECT r1.`a`, r2.`b` FROM `c`.`s`.`t1` r1 JOIN `c`.`s`.`t2` r2 ON (r1.`k` = r2.`k`) WHERE …
//! ```
//!
//! and, when the query groups the joined rows (`GetForeignUpperPaths`, GROUP_AGG), the GROUP BY,
//! aggregates and HAVING go along too.
//!
//! Only what we can say exactly in Databricks SQL is pushed: columns, constants, comparisons,
//! LIKE/ILIKE, IN lists, AND/OR/NOT, IS [NOT] NULL, widening integer casts, and
//! COUNT/SUM/MIN/MAX and AVG of floats (DISTINCT allowed). Any other clause — arithmetic (integer division
//! differs), functions, CASE, parameters — leaves the whole join to PostgreSQL as before, so
//! the answer never depends on this module, only the transfer does.
//!
//! The wrapper framework's own callbacks still plan and run single-table scans; we install
//! dispatchers (`fdw_routine_hook`) that recognise our plans by their `fdw_private` (first
//! element a text constant; the framework's starts with an int4) and hand everything else on.

use crate::{literal, qi, DatabricksFdw, DbxError};
use pgrx::pg_sys;
use pgrx::prelude::*;
use pgrx::{AllocatedByRust, IntoDatum, PgMemoryContexts};
use std::collections::HashMap;
use std::ffi::{c_void, CStr, CString};
use std::ptr;
use std::sync::OnceLock;
use supabase_wrappers::prelude::*;

const MARK: &str = "databricks_fdw:pushdown";

/// `databricks_fdw.pushdown` (default on): off plans every Databricks table on its own again,
/// as before this module — the reference to compare against, and the switch if a pushed
/// statement ever misbehaves (`SET databricks_fdw.pushdown = off`, or per role/database).
pub(crate) static PUSHDOWN: pgrx::GucSetting<bool> = pgrx::GucSetting::<bool>::new(true);

pub(crate) fn define_gucs() {
    pgrx::GucRegistry::define_bool_guc(
        c"databricks_fdw.pushdown",
        c"Send joins (and GROUP BY/ORDER BY over them) of one Databricks server as one remote statement.",
        c"Off: each Databricks table is fetched on its own and joined in PostgreSQL.",
        &PUSHDOWN,
        pgrx::GucContext::Userset,
        pgrx::GucFlags::default(),
    );
}

struct Orig {
    paths: pg_sys::GetForeignPaths_function,
    plan: pg_sys::GetForeignPlan_function,
    upper: pg_sys::GetForeignUpperPaths_function,
    begin: pg_sys::BeginForeignScan_function,
    iter: pg_sys::IterateForeignScan_function,
    rescan: pg_sys::ReScanForeignScan_function,
    end: pg_sys::EndForeignScan_function,
    explain: pg_sys::ExplainForeignScan_function,
}

static ORIG: OnceLock<Orig> = OnceLock::new();

fn orig() -> &'static Orig {
    ORIG.get().expect("databricks_fdw: pushdown callbacks not installed")
}

pub(crate) fn install(r: &mut supabase_wrappers::FdwRoutine<AllocatedByRust>) {
    let _ = ORIG.set(Orig {
        paths: r.GetForeignPaths,
        plan: r.GetForeignPlan,
        upper: r.GetForeignUpperPaths,
        begin: r.BeginForeignScan,
        iter: r.IterateForeignScan,
        rescan: r.ReScanForeignScan,
        end: r.EndForeignScan,
        explain: r.ExplainForeignScan,
    });
    r.GetForeignPaths = Some(get_paths);
    r.GetForeignJoinPaths = Some(get_join_paths);
    r.GetForeignUpperPaths = Some(get_upper_paths);
    r.GetForeignPlan = Some(get_plan);
    r.BeginForeignScan = Some(begin_scan);
    r.IterateForeignScan = Some(iterate_scan);
    r.ReScanForeignScan = Some(rescan_scan);
    r.EndForeignScan = Some(end_scan);
    r.ExplainForeignScan = Some(explain_scan);
}

// ------------------------------------------------------------------------------------------- lists
unsafe fn items<T>(list: *mut pg_sys::List) -> Vec<*mut T> {
    if list.is_null() {
        return Vec::new();
    }
    (0..(*list).length as usize).map(|i| (*(*list).elements.add(i)).ptr_value as *mut T).collect()
}

unsafe fn is_a(node: *mut pg_sys::Node, tag: pg_sys::NodeTag) -> bool {
    !node.is_null() && (*node).type_ == tag
}

/// DefElem option list → map (server or table options).
pub(crate) unsafe fn defelems(list: *mut pg_sys::List) -> HashMap<String, String> {
    let mut out = HashMap::new();
    for def in items::<pg_sys::DefElem>(list) {
        let name = CStr::from_ptr((*def).defname).to_string_lossy().into_owned();
        let val = CStr::from_ptr(pg_sys::defGetString(def)).to_string_lossy().into_owned();
        out.insert(name, val);
    }
    out
}

// ------------------------------------------------------------------------------------------- deparse
/// Renders planner expressions over the base rels in `relids` as Databricks SQL, each column
/// as `r<rti>.<col>`. `None` means "not something we can say exactly" — the caller then does
/// not push down at all.
struct Dp {
    root: *mut pg_sys::PlannerInfo,
    relids: pg_sys::Relids,
    aggregates: bool,
}

/// A value known when the scan starts — the result of an InitPlan (`= ANY(ARRAY(SELECT …))`),
/// an outer row's value in a correlated subquery, a prepared statement's parameter — stands in
/// the remote SQL as `<mark>kind:id:type<mark>` until then.
const PARAM_MARK: char = '\u{1}';

unsafe fn param_token(p: *mut pg_sys::Param) -> Option<String> {
    let kind = match (*p).paramkind {
        pg_sys::ParamKind::PARAM_EXTERN => 'x',
        pg_sys::ParamKind::PARAM_EXEC => 'e',
        _ => return None,
    };
    Some(format!("{PARAM_MARK}{kind}:{}:{}{PARAM_MARK}", (*p).paramid, (*p).paramtype.to_u32()))
}

/// The remote SQL in pieces: text, and at every other place a parameter.
fn param_pieces(sql: &str) -> Vec<&str> {
    sql.split(PARAM_MARK).collect()
}

/// The parameters of the remote SQL, in order, as expressions of the plan: the planner and the
/// executor see by them what the scan depends on.
unsafe fn param_exprs(sql: &str) -> *mut pg_sys::List {
    let mut list = ptr::null_mut();
    for token in param_pieces(sql).into_iter().skip(1).step_by(2) {
        let mut parts = token.split(':');
        let (Some(kind), Some(id), Some(ty)) =
            (parts.next(), parts.next().and_then(|x| x.parse().ok()), parts.next().and_then(|x| x.parse::<u32>().ok()))
        else {
            pgrx::error!("databricks_fdw: a parameter of the pushed-down scan is not readable");
        };
        let ty = pg_sys::Oid::from(ty);
        let p = pg_sys::palloc0(std::mem::size_of::<pg_sys::Param>()) as *mut pg_sys::Param;
        (*p).xpr.type_ = pg_sys::NodeTag::T_Param;
        (*p).paramkind = if kind == "x" { pg_sys::ParamKind::PARAM_EXTERN } else { pg_sys::ParamKind::PARAM_EXEC };
        (*p).paramid = id;
        (*p).paramtype = ty;
        (*p).paramtypmod = -1;
        (*p).paramcollid = pg_sys::get_typcollation(ty);
        (*p).location = -1;
        list = pg_sys::lappend(list, p as *mut c_void);
    }
    list
}

/// Can a value of this type be written into the remote SQL?
fn sendable(oid: pg_sys::Oid) -> bool {
    is_text(oid) || int_rank(oid) > 0 || matches!(oid, pg_sys::BOOLOID | pg_sys::FLOAT4OID | pg_sys::FLOAT8OID | pg_sys::NUMERICOID | pg_sys::DATEOID | pg_sys::TIMESTAMPOID | pg_sys::TIMESTAMPTZOID)
}

/// What follows `x` in the remote SQL for `x = ANY(array)`.
unsafe fn in_list(array: Option<pg_sys::Datum>, typ: pg_sys::Oid) -> Option<String> {
    let Some(array) = array else { return Some("IN (NULL)".into()) };
    let cells = supabase_wrappers::qual::form_array_from_datum(array, false, typ)?;
    let mut vals = cells.iter().map(literal).collect::<Option<Vec<String>>>()?;
    if pg_sys::array_contains_nulls(pg_sys::pg_detoast_datum(array.cast_mut_ptr()) as *mut pg_sys::ArrayType) {
        vals.push("NULL".into());
    }
    // equal to none of no values, also when x is null
    Some(if vals.is_empty() { "IS NULL AND FALSE".into() } else { format!("IN ({})", vals.join(", ")) })
}

const COMPARE: &[&str] = &["=", "<>", "<", ">", "<=", ">="];

fn int_rank(oid: pg_sys::Oid) -> u8 {
    match oid {
        pg_sys::INT2OID => 1,
        pg_sys::INT4OID => 2,
        pg_sys::INT8OID => 3,
        _ => 0,
    }
}

impl Dp {
    unsafe fn all(&self, list: *mut pg_sys::List) -> Option<Vec<String>> {
        items::<pg_sys::Node>(list).into_iter().map(|n| self.expr(n)).collect()
    }

    unsafe fn expr(&self, node: *mut pg_sys::Node) -> Option<String> {
        if node.is_null() {
            return None;
        }
        match (*node).type_ {
            pg_sys::NodeTag::T_Var => {
                let v = node as *mut pg_sys::Var;
                if (*v).varlevelsup != 0 || (*v).varattno <= 0 || !pg_sys::bms_is_member((*v).varno, self.relids) {
                    return None;
                }
                let rte = pg_sys::planner_rt_fetch((*v).varno as pg_sys::Index, self.root);
                if rte.is_null() || (*rte).rtekind != pg_sys::RTEKind::RTE_RELATION {
                    return None;
                }
                let name = pg_sys::get_attname((*rte).relid, (*v).varattno, true);
                if name.is_null() {
                    return None;
                }
                Some(format!("r{}.{}", (*v).varno, qi(&CStr::from_ptr(name).to_string_lossy())))
            }
            pg_sys::NodeTag::T_Const => {
                let c = node as *mut pg_sys::Const;
                if (*c).constisnull {
                    return Some("NULL".into());
                }
                let cell = Cell::from_polymorphic_datum((*c).constvalue, false, (*c).consttype)?;
                literal(&cell)
            }
            pg_sys::NodeTag::T_Param => {
                let p = node as *mut pg_sys::Param;
                if !sendable((*p).paramtype) {
                    return None;
                }
                param_token(p)
            }
            pg_sys::NodeTag::T_RelabelType => self.expr((*(node as *mut pg_sys::RelabelType)).arg as _),
            pg_sys::NodeTag::T_FuncExpr => {
                let f = node as *mut pg_sys::FuncExpr;
                let args = items::<pg_sys::Node>((*f).args);
                if (*f).funcformat != pg_sys::CoercionForm::COERCE_IMPLICIT_CAST
                    && (*f).funcformat != pg_sys::CoercionForm::COERCE_EXPLICIT_CAST
                {
                    return self.string_func(f, &args);
                }
                // only casts that cannot change a value: integer widening, integer/float4 → float8
                if args.len() != 1 {
                    return None;
                }
                let from = pg_sys::exprType(args[0]);
                let to = (*f).funcresulttype;
                let ty = match to {
                    pg_sys::INT4OID | pg_sys::INT8OID if int_rank(from) > 0 && int_rank(from) < int_rank(to) => {
                        if to == pg_sys::INT4OID { "INT" } else { "BIGINT" }
                    }
                    pg_sys::NUMERICOID if int_rank(from) > 0 => "DECIMAL(20,0)",
                    pg_sys::FLOAT8OID if int_rank(from) > 0 || from == pg_sys::FLOAT4OID => "DOUBLE",
                    _ => return None,
                };
                Some(format!("CAST({} AS {ty})", self.expr(args[0])?))
            }
            pg_sys::NodeTag::T_OpExpr => {
                let o = node as *mut pg_sys::OpExpr;
                let args = items::<pg_sys::Node>((*o).args);
                if args.len() != 2 || (*o).opno.to_u32() >= pg_sys::FirstNormalObjectId {
                    return None;
                }
                let name = pg_sys::get_opname((*o).opno);
                if name.is_null() {
                    return None;
                }
                let op = CStr::from_ptr(name).to_string_lossy().into_owned();
                // + - * of integers and floats: same type rules, and the warehouse (ANSI mode, the
                // SQL warehouse default) raises on integer overflow as PostgreSQL does. Not `/`
                // (integer division truncates here, not there) nor numeric (DECIMAL(38) limits).
                if matches!(op.as_str(), "+" | "-" | "*") {
                    let arith = |t: pg_sys::Oid| int_rank(t) > 0 || t == pg_sys::FLOAT4OID || t == pg_sys::FLOAT8OID;
                    if !arith(pg_sys::exprType(args[0])) || !arith(pg_sys::exprType(args[1])) || !arith((*o).opresulttype) {
                        return None;
                    }
                    return Some(format!("({} {op} {})", self.expr(args[0])?, self.expr(args[1])?));
                }
                // text || text: NULL if either side is, on both
                if op == "||" {
                    if !is_text(pg_sys::exprType(args[0])) || !is_text(pg_sys::exprType(args[1])) || !is_text((*o).opresulttype) {
                        return None;
                    }
                    return Some(format!("({} || {})", self.expr(args[0])?, self.expr(args[1])?));
                }
                let sql_op = match op.as_str() {
                    o if COMPARE.contains(&o) => o,
                    "~~" => "LIKE",
                    "!~~" => "NOT LIKE",
                    "~~*" => "ILIKE",
                    "!~~*" => "NOT ILIKE",
                    _ => return None,
                };
                Some(format!("({} {sql_op} {})", self.expr(args[0])?, self.expr(args[1])?))
            }
            pg_sys::NodeTag::T_ScalarArrayOpExpr => {
                let s = node as *mut pg_sys::ScalarArrayOpExpr;
                let args = items::<pg_sys::Node>((*s).args);
                if !(*s).useOr || args.len() != 2 {
                    return None;
                }
                let array = strip(args[1]);
                let name = pg_sys::get_opname((*s).opno);
                if name.is_null() || CStr::from_ptr(name).to_bytes() != b"=" || (*s).opno.to_u32() >= pg_sys::FirstNormalObjectId {
                    return None;
                }
                let elements = pg_sys::get_element_type(pg_sys::exprType(array));
                if !sendable(elements) {
                    return None;
                }
                let list = if is_a(array, pg_sys::NodeTag::T_Const) {
                    let c = array as *mut pg_sys::Const;
                    in_list((!(*c).constisnull).then_some((*c).constvalue), (*c).consttype)?
                } else if is_a(array, pg_sys::NodeTag::T_Param) {
                    param_token(array as *mut pg_sys::Param)?
                } else {
                    return None;
                };
                Some(format!("({} {list})", self.expr(args[0])?))
            }
            pg_sys::NodeTag::T_BoolExpr => {
                let b = node as *mut pg_sys::BoolExpr;
                let parts = self.all((*b).args)?;
                match (*b).boolop {
                    pg_sys::BoolExprType::AND_EXPR => Some(format!("({})", parts.join(" AND "))),
                    pg_sys::BoolExprType::OR_EXPR => Some(format!("({})", parts.join(" OR "))),
                    pg_sys::BoolExprType::NOT_EXPR if parts.len() == 1 => Some(format!("(NOT {})", parts[0])),
                    _ => None,
                }
            }
            pg_sys::NodeTag::T_CaseExpr => {
                let c = node as *mut pg_sys::CaseExpr;
                let mut sql = String::from("CASE");
                if !(*c).arg.is_null() {
                    // simple CASE: each WHEN is "CaseTestExpr = value"; say it as a searched CASE
                    return None;
                }
                for w in items::<pg_sys::CaseWhen>((*c).args) {
                    sql.push_str(&format!(" WHEN {} THEN {}", self.expr((*w).expr as _)?, self.expr((*w).result as _)?));
                }
                if !(*c).defresult.is_null() {
                    sql.push_str(&format!(" ELSE {}", self.expr((*c).defresult as _)?));
                }
                sql.push_str(" END");
                Some(sql)
            }
            pg_sys::NodeTag::T_CoerceViaIO => {
                let c = node as *mut pg_sys::CoerceViaIO;
                let from = pg_sys::exprType((*c).arg as _);
                // integer → text prints the same digits on both sides
                if (*c).resulttype == pg_sys::TEXTOID && int_rank(from) > 0 {
                    return Some(format!("CAST({} AS STRING)", self.expr((*c).arg as _)?));
                }
                // text → integer: digits with an optional sign and surrounding blanks read the
                // same; anything else is an error here and (ANSI mode, the SQL warehouse default)
                // CAST_INVALID_INPUT there — never a different number. (PostgreSQL 16 also reads
                // '0x1F' and '1_000'; the warehouse refuses those.)
                if is_text(from) {
                    let ty = match (*c).resulttype {
                        pg_sys::INT2OID => "SMALLINT",
                        pg_sys::INT4OID => "INT",
                        pg_sys::INT8OID => "BIGINT",
                        _ => return None,
                    };
                    return Some(format!("CAST({} AS {ty})", self.expr((*c).arg as _)?));
                }
                None
            }
            pg_sys::NodeTag::T_NullTest => {
                let n = node as *mut pg_sys::NullTest;
                if (*n).argisrow {
                    return None;
                }
                let arg = self.expr((*n).arg as _)?;
                Some(match (*n).nulltesttype {
                    pg_sys::NullTestType::IS_NULL => format!("({arg} IS NULL)"),
                    _ => format!("({arg} IS NOT NULL)"),
                })
            }
            pg_sys::NodeTag::T_Aggref if self.aggregates => {
                let a = node as *mut pg_sys::Aggref;
                if (*a).aggfnoid.to_u32() >= pg_sys::FirstNormalObjectId
                    || !(*a).aggorder.is_null()
                    || !(*a).aggfilter.is_null()
                    || !(*a).aggdirectargs.is_null()
                    || (*a).aggvariadic
                    || (*a).aggkind != b'n' as std::ffi::c_char
                    || (*a).aggsplit != pg_sys::AggSplit::AGGSPLIT_SIMPLE
                {
                    return None;
                }
                let name = pg_sys::get_func_name((*a).aggfnoid);
                if name.is_null() {
                    return None;
                }
                let func = match CStr::from_ptr(name).to_bytes() {
                    b"count" => "COUNT",
                    b"sum" => "SUM",
                    b"avg" => "AVG",
                    b"min" => "MIN",
                    b"max" => "MAX",
                    _ => return None,
                };
                if (*a).aggstar {
                    return (func == "COUNT").then(|| "COUNT(*)".to_string());
                }
                let args = items::<pg_sys::TargetEntry>((*a).args);
                if args.len() != 1 {
                    return None;
                }
                // AVG of integers/numerics is numeric in PostgreSQL (16+ significant digits) but
                // double in Databricks — the last digits would differ. Floats agree: push only those.
                let arg_type = pg_sys::exprType((*args[0]).expr as _);
                if func == "AVG" && arg_type != pg_sys::FLOAT8OID && arg_type != pg_sys::FLOAT4OID {
                    return None;
                }
                let arg = self.expr((*args[0]).expr as _)?;
                let distinct = if (*a).aggdistinct.is_null() { "" } else { "DISTINCT " };
                Some(format!("{func}({distinct}{arg})"))
            }
            _ => None,
        }
    }
}

fn is_text(oid: pg_sys::Oid) -> bool {
    oid == pg_sys::TEXTOID || oid == pg_sys::VARCHAROID
}

/// A non-negative integer constant (the node as the planner left it: `1 + 1` is already `2`).
unsafe fn const_int(node: *mut pg_sys::Node) -> Option<i64> {
    let n = strip(node);
    if !is_a(n, pg_sys::NodeTag::T_Const) {
        return None;
    }
    let c = n as *mut pg_sys::Const;
    if (*c).constisnull {
        return None;
    }
    match Cell::from_polymorphic_datum((*c).constvalue, false, (*c).consttype)? {
        Cell::I16(v) => Some(v as i64),
        Cell::I32(v) => Some(v as i64),
        Cell::I64(v) => Some(v),
        _ => None,
    }
}

impl Dp {
    /// Built-in string functions that give the same string on the warehouse — a code rebuilt
    /// to join on it (`'L' || lpad(no::text, 8, '0')`, `substring(ref from 2)::int`) otherwise
    /// kept the join here, with each side fetched whole. Positions and lengths must be
    /// constants in the range where both sides agree: PostgreSQL counts a start below 1 and a
    /// negative length its own way.
    unsafe fn string_func(&self, f: *mut pg_sys::FuncExpr, args: &[*mut pg_sys::Node]) -> Option<String> {
        if (*f).funcid.to_u32() >= pg_sys::FirstNormalObjectId || (*f).funcvariadic || (*f).funcretset {
            return None;
        }
        let name = pg_sys::get_func_name((*f).funcid);
        if name.is_null() || args.is_empty() || !is_text(pg_sys::exprType(args[0])) {
            return None;
        }
        let name = CStr::from_ptr(name).to_string_lossy().into_owned();
        let text_result = is_text((*f).funcresulttype);
        match (name.as_str(), args.len()) {
            ("substring" | "substr", 2 | 3) if text_result => {
                if pg_sys::exprType(args[1]) != pg_sys::INT4OID || const_int(args[1])? < 1 {
                    return None;
                }
                let s = self.expr(args[0])?;
                let from = const_int(args[1])?;
                match args.get(2) {
                    None => Some(format!("substring({s}, {from})")),
                    Some(n) if pg_sys::exprType(*n) == pg_sys::INT4OID && const_int(*n)? >= 0 => {
                        Some(format!("substring({s}, {from}, {})", const_int(*n)?))
                    }
                    _ => None,
                }
            }
            ("left" | "right", 2) if text_result => {
                let n = const_int(args[1])?;
                (n >= 0).then_some(())?;
                Some(format!("{name}({}, {n})", self.expr(args[0])?))
            }
            ("lpad" | "rpad", 2 | 3) if text_result => {
                let n = const_int(args[1])?;
                (n >= 0).then_some(())?;
                let fill = match args.get(2) {
                    None => "' '".to_string(),
                    Some(x) => {
                        let x = strip(*x);
                        if !is_a(x, pg_sys::NodeTag::T_Const) || (*(x as *mut pg_sys::Const)).constisnull {
                            return None;
                        }
                        let c = x as *mut pg_sys::Const;
                        match Cell::from_polymorphic_datum((*c).constvalue, false, (*c).consttype)? {
                            Cell::String(v) if !v.is_empty() => literal(&Cell::String(v))?,
                            _ => return None,
                        }
                    }
                };
                Some(format!("{name}({}, {n}, {fill})", self.expr(args[0])?))
            }
            // a pattern made of a column's text (`a LIKE replace(b, '_', '\_') || '%'`)
            ("replace", 3) if text_result => {
                let constant = |x: *mut pg_sys::Node| {
                    let x = strip(x);
                    if !is_a(x, pg_sys::NodeTag::T_Const) {
                        return None;
                    }
                    let c = x as *mut pg_sys::Const;
                    match Cell::from_polymorphic_datum((*c).constvalue, (*c).constisnull, (*c).consttype)? {
                        Cell::String(v) => Some(v),
                        _ => None,
                    }
                };
                let (from, to) = (constant(args[1])?, constant(args[2])?);
                // an empty search string: nothing to replace here, every position there
                (!from.is_empty()).then_some(())?;
                Some(format!("replace({}, {}, {})", self.expr(args[0])?, literal(&Cell::String(from))?, literal(&Cell::String(to))?))
            }
            // characters, not bytes, on both
            ("char_length" | "character_length" | "length", 1) if (*f).funcresulttype == pg_sys::INT4OID => {
                Some(format!("char_length({})", self.expr(args[0])?))
            }
            _ => None,
        }
    }
}

// ------------------------------------------------------------------------------------------- join planning
/// A rel we can say as one FROM item. `conds` are filters still owed by it — placed by the
/// join above (WHERE, or the ON of an outer join when this rel is its nullable side).
struct Rel {
    from: String,
    conds: Vec<String>,
    is_join: bool,
}

unsafe fn describe(root: *mut pg_sys::PlannerInfo, rel: *mut pg_sys::RelOptInfo) -> Option<Rel> {
    match (*rel).reloptkind {
        pg_sys::RelOptKind::RELOPT_BASEREL => {
            let rti = (*rel).relid;
            let rte = pg_sys::planner_rt_fetch(rti, root);
            if rte.is_null() || (*rte).rtekind != pg_sys::RTEKind::RTE_RELATION {
                return None;
            }
            let ft = pg_sys::GetForeignTable((*rte).relid);
            let opts = defelems((*ft).options);
            let table = opts.get("table").or_else(|| opts.get("object"))?.clone();
            let dp = Dp { root, relids: (*rel).relids, aggregates: false };
            let mut conds = Vec::new();
            for ri in items::<pg_sys::RestrictInfo>((*rel).baserestrictinfo) {
                conds.push(dp.expr((*ri).clause as _)?);
            }
            Some(Rel { from: format!("{table} r{rti}"), conds, is_join: false })
        }
        pg_sys::RelOptKind::RELOPT_JOINREL => {
            let j = (*rel).fdw_private as *const Rel;
            if j.is_null() {
                return None;
            }
            Some(Rel { from: (*j).from.clone(), conds: (*j).conds.clone(), is_join: true })
        }
        _ => None,
    }
}

fn select_sql(cols: &[String], from: &str, conds: &[String]) -> String {
    let list = if cols.is_empty() { "NULL".to_string() } else { cols.join(", ") };
    let mut sql = format!("SELECT {list} FROM {from}");
    if !conds.is_empty() {
        sql.push_str(&format!(" WHERE {}", conds.join(" AND ")));
    }
    sql
}

extern "C" {
    // pg_locale.h — exported by the server, not bound by pgrx
    fn lc_collate_is_c(collation: pg_sys::Oid) -> bool;
}

/// Can Databricks order values of this type (and collation) exactly as PostgreSQL does?
/// Numbers (NaN last in both), dates, timestamps, booleans; strings only under a C collation —
/// byte order, which is Databricks' UTF8_BINARY. Anything else could pick or order other rows.
unsafe fn sorts_alike(typ: pg_sys::Oid, coll: pg_sys::Oid) -> bool {
    match typ {
        pg_sys::INT2OID | pg_sys::INT4OID | pg_sys::INT8OID | pg_sys::NUMERICOID | pg_sys::FLOAT4OID
        | pg_sys::FLOAT8OID | pg_sys::DATEOID | pg_sys::TIMESTAMPOID | pg_sys::TIMESTAMPTZOID | pg_sys::BOOLOID => true,
        pg_sys::TEXTOID | pg_sys::VARCHAROID | pg_sys::BPCHAROID => {
            pg_sys::GetDatabaseEncoding() == pg_sys::pg_enc::PG_UTF8 as i32 && coll != pg_sys::InvalidOid && lc_collate_is_c(coll)
        }
        _ => false,
    }
}

/// ` ORDER BY …` for `pathkeys` over the rels in `dp.relids`, or `None` when a key cannot be
/// said remotely or Databricks would order it differently. An empty list gives "".
unsafe fn sort_keys(dp: &Dp, pathkeys: *mut pg_sys::List) -> Option<String> {
    let mut keys = Vec::new();
    for pk in items::<pg_sys::PathKey>(pathkeys) {
        let ec = (*pk).pk_eclass;
        if (*ec).ec_has_volatile {
            return None;
        }
        let key = items::<pg_sys::EquivalenceMember>((*ec).ec_members).into_iter().find_map(|em| {
            if (*em).em_is_child || (*em).em_is_const || !pg_sys::bms_is_subset((*em).em_relids, dp.relids) {
                return None;
            }
            if !sorts_alike(pg_sys::exprType((*em).em_expr as _), (*ec).ec_collation) {
                return None;
            }
            dp.expr((*em).em_expr as _)
        })?;
        let dir = if (*pk).pk_strategy == pg_sys::BTGreaterStrategyNumber as i32 { "DESC" } else { "ASC" };
        let nulls = if (*pk).pk_nulls_first { "FIRST" } else { "LAST" };
        keys.push(format!("{key} {dir} NULLS {nulls}"));
    }
    Some(if keys.is_empty() { String::new() } else { format!(" ORDER BY {}", keys.join(", ")) })
}

/// How many rows the query's LIMIT (+ OFFSET, which the local Limit node still skips) can need
/// from a rel whose rows reach the LIMIT unchanged — `grouped`: the rel is the GROUP BY output,
/// else it must be the whole join with no grouping above. `None`: no constant LIMIT, or
/// something in between (DISTINCT, window functions, SRFs, set operations…) changes the rows.
unsafe fn limit_rows(root: *mut pg_sys::PlannerInfo, rel: *mut pg_sys::RelOptInfo, grouped: bool) -> Option<i64> {
    let parse = (*root).parse;
    if !(*parse).distinctClause.is_null()
        || (*parse).hasWindowFuncs
        || (*parse).hasTargetSRFs
        || !(*parse).setOperations.is_null()
        || !(*parse).groupingSets.is_null()
    {
        return None;
    }
    if !grouped
        && (!pg_sys::bms_equal((*rel).relids, (*root).all_baserels)
            || !(*parse).groupClause.is_null()
            || (*parse).hasAggs
            || !(*parse).havingQual.is_null())
    {
        return None;
    }
    let int8 = |n: *mut pg_sys::Node| -> Option<Option<i64>> {
        if n.is_null() {
            return Some(None);
        }
        if !is_a(n, pg_sys::NodeTag::T_Const) {
            return None; // a parameter or expression: not known while planning
        }
        let c = n as *mut pg_sys::Const;
        Some(i64::from_polymorphic_datum((*c).constvalue, (*c).constisnull, (*c).consttype))
    };
    let count = int8((*parse).limitCount)??;
    let offset = int8((*parse).limitOffset)?.unwrap_or(0);
    Some(count.saturating_add(offset))
}

/// Adds our path(s) for `rel`: the remote SQL `base` as is, and — when the query wants an order
/// (`pathkeys`) that Databricks gives identically — the same SQL with ORDER BY (and LIMIT, when
/// `limit` is known), marked sorted. Without the sorted one a LIMIT above a GROUP BY or merge join
/// made PostgreSQL prefer fetching the tables presorted and joining locally: our path, unsorted,
/// needed a Sort over its (guessed, huge) row count first.
unsafe fn add_paths(
    root: *mut pg_sys::PlannerInfo,
    rel: *mut pg_sys::RelOptInfo,
    upper_target: *mut pg_sys::PathTarget,
    base: &str,
    ncols: usize,
    server: pg_sys::Oid,
    relids: pg_sys::Relids,
    rows: f64,
    order: Option<String>,
    pathkeys: *mut pg_sys::List,
    limit: Option<i64>,
    cost: impl Fn(f64) -> f64,
) {
    // Kept with the path: PostgreSQL may give the path another target later on (a projection put
    // off until after the LIMIT), and the remote SELECT stays what it is.
    let target = if upper_target.is_null() { (*rel).reltarget } else { upper_target };
    let row = scan_row(target);
    let add = |sql: String, rows: f64, total: f64, keys: *mut pg_sys::List| {
        let private = pg_sys::lappend(make_private(&sql, server, ncols, relids), row as *mut c_void);
        let path = if (*rel).reloptkind == pg_sys::RelOptKind::RELOPT_BASEREL {
            pg_sys::create_foreignscan_path(root, rel, ptr::null_mut(), rows, 0.0, total, keys, ptr::null_mut(), ptr::null_mut(), private)
        } else if upper_target.is_null() {
            pg_sys::create_foreign_join_path(root, rel, ptr::null_mut(), rows, 0.0, total, keys, ptr::null_mut(), ptr::null_mut(), private)
        } else {
            pg_sys::create_foreign_upper_path(root, rel, upper_target, rows, 0.0, total, keys, ptr::null_mut(), private)
        };
        pg_sys::add_path(rel, path as *mut pg_sys::Path);
    };
    let sorted = match &order {
        Some(o) if !o.is_empty() => Some(o.clone()),
        _ => None,
    };
    match (sorted, limit) {
        (Some(o), Some(n)) => {
            // ORDER BY … LIMIT n: the same rows PostgreSQL would keep, already in order
            let r = rows.min(n as f64);
            add(format!("{base}{o} LIMIT {n}"), r, cost(r), pathkeys);
        }
        (Some(o), None) => {
            add(base.to_string(), rows, cost(rows), ptr::null_mut());
            // sorting remotely is not free: only worth it where the order is used
            add(format!("{base}{o}"), rows, cost(rows) * 1.05 + 1.0, pathkeys);
        }
        (None, Some(n)) if pathkeys.is_null() => {
            let r = rows.min(n as f64);
            add(format!("{base} LIMIT {n}"), r, cost(r), ptr::null_mut());
        }
        _ => add(base.to_string(), rows, cost(rows), ptr::null_mut()),
    }
}

/// The columns of `target` as the target list of the scan that reads them.
unsafe fn scan_row(target: *mut pg_sys::PathTarget) -> *mut pg_sys::List {
    let mut list: *mut pg_sys::List = ptr::null_mut();
    for (n, e) in items::<pg_sys::Expr>((*target).exprs).into_iter().enumerate() {
        let e = pg_sys::copyObjectImpl(e as *const c_void) as *mut pg_sys::Expr;
        let tle = pg_sys::makeTargetEntry(e, (n + 1) as pg_sys::AttrNumber, ptr::null_mut(), false);
        if !(*target).sortgrouprefs.is_null() {
            (*tle).ressortgroupref = *(*target).sortgrouprefs.add(n);
        }
        list = pg_sys::lappend(list, tle as *mut c_void);
    }
    list
}

/// `fdw_private` of our plans: MARK, the remote SQL, the server, how many columns the SELECT
/// lists, then the base relids inside. A path has the row of the scan (`scan_row`) after them.
unsafe fn make_private(sql: &str, server: pg_sys::Oid, ncols: usize, relids: pg_sys::Relids) -> *mut pg_sys::List {
    let text = |s: &str| {
        pg_sys::makeConst(pg_sys::TEXTOID, -1, pg_sys::InvalidOid, -1, s.to_string().into_datum().unwrap(), false, false)
            as *mut c_void
    };
    let int4 = |v: i32| {
        pg_sys::makeConst(pg_sys::INT4OID, -1, pg_sys::InvalidOid, 4, v.into_datum().unwrap(), false, true) as *mut c_void
    };
    let mut list = pg_sys::lappend(ptr::null_mut(), text(MARK));
    list = pg_sys::lappend(list, text(sql));
    list = pg_sys::lappend(list, int4(server.to_u32() as i32));
    list = pg_sys::lappend(list, int4(ncols as i32));
    let mut x = -1;
    loop {
        x = pg_sys::bms_next_member(relids, x);
        if x < 0 {
            break;
        }
        list = pg_sys::lappend(list, int4(x));
    }
    list
}

struct Private {
    sql: String,
    server: pg_sys::Oid,
    ncols: usize,
    relids: Vec<i32>,
}

/// Ours iff the list starts with a text constant (the framework's starts with an int4 oid).
unsafe fn is_ours(list: *mut pg_sys::List) -> bool {
    let first = items::<pg_sys::Node>(list).into_iter().next();
    matches!(first, Some(n) if is_a(n, pg_sys::NodeTag::T_Const) && (*(n as *mut pg_sys::Const)).consttype == pg_sys::TEXTOID)
}

unsafe fn read_private(list: *mut pg_sys::List) -> Option<Private> {
    if !is_ours(list) {
        return None;
    }
    let consts: Vec<*mut pg_sys::Const> =
        items::<pg_sys::Node>(list).into_iter().filter(|n| is_a(*n, pg_sys::NodeTag::T_Const)).map(|n| n as _).collect();
    let text = |c: *mut pg_sys::Const| String::from_datum((*c).constvalue, (*c).constisnull);
    let int4 = |c: *mut pg_sys::Const| i32::from_datum((*c).constvalue, (*c).constisnull);
    if consts.len() < 4 || text(consts[0])? != MARK {
        return None;
    }
    Some(Private {
        sql: text(consts[1])?,
        server: pg_sys::Oid::from(int4(consts[2])? as u32),
        ncols: int4(consts[3])? as usize,
        relids: consts[4..].iter().filter_map(|c| int4(*c)).collect(),
    })
}

// ------------------------------------------------------------------------------------------- single tables
/// Stands for the SELECT list of a single-table path until the plan knows which columns it needs.
const COLS: &str = "__databricks_fdw_cols__";

unsafe fn strip(mut n: *mut pg_sys::Node) -> *mut pg_sys::Node {
    while is_a(n, pg_sys::NodeTag::T_RelabelType) {
        n = (*(n as *mut pg_sys::RelabelType)).arg as _;
    }
    n
}

/// Would supabase-wrappers hand this clause to `begin_scan` as a qual? (`qual.rs`: a column
/// compared with a constant or parameter, IS [NOT] NULL, = ANY(array), a boolean column, NOT of
/// one.) Anything else is only checked here, after the source has sent every row.
unsafe fn framework_takes(clause: *mut pg_sys::Node) -> bool {
    let n = strip(clause);
    let var = |x: *mut pg_sys::Node| is_a(strip(x), pg_sys::NodeTag::T_Var);
    let value = |x: *mut pg_sys::Node| {
        let x = strip(x);
        is_a(x, pg_sys::NodeTag::T_Const) || is_a(x, pg_sys::NodeTag::T_Param)
    };
    match (*n).type_ {
        pg_sys::NodeTag::T_OpExpr => {
            let a = items::<pg_sys::Node>((*(n as *mut pg_sys::OpExpr)).args);
            a.len() == 2 && ((var(a[0]) && value(a[1])) || (value(a[0]) && var(a[1])))
        }
        pg_sys::NodeTag::T_ScalarArrayOpExpr => {
            let a = items::<pg_sys::Node>((*(n as *mut pg_sys::ScalarArrayOpExpr)).args);
            a.len() == 2 && var(a[0]) && is_a(strip(a[1]), pg_sys::NodeTag::T_Const)
        }
        pg_sys::NodeTag::T_NullTest => var((*(n as *mut pg_sys::NullTest)).arg as _),
        pg_sys::NodeTag::T_BooleanTest => var((*(n as *mut pg_sys::BooleanTest)).arg as _),
        pg_sys::NodeTag::T_Var => true,
        pg_sys::NodeTag::T_BoolExpr => {
            let b = n as *mut pg_sys::BoolExpr;
            let a = items::<pg_sys::Node>((*b).args);
            (*b).boolop == pg_sys::BoolExprType::NOT_EXPR && a.len() == 1 && var(a[0])
        }
        _ => false,
    }
}

/// A scan of one table whose WHERE has a clause the framework cannot send — `a = 1 OR b LIKE
/// '%x%'`, `col1 = col2`, `lower(c) = …` — fetched the whole table to filter it here (800k
/// rows, ~26 s for a search over a few columns). When every clause can be said in Databricks
/// SQL (`Dp`), we add a path that sends the whole WHERE, and ORDER BY / LIMIT with it.
#[pg_guard]
unsafe extern "C-unwind" fn get_paths(root: *mut pg_sys::PlannerInfo, baserel: *mut pg_sys::RelOptInfo, foreigntableid: pg_sys::Oid) {
    if let Some(f) = orig().paths {
        f(root, baserel, foreigntableid);
    }
    if !PUSHDOWN.get() {
        return;
    }
    let parse = (*root).parse;
    if (*parse).commandType != pg_sys::CmdType::CMD_SELECT
        || !(*root).rowMarks.is_null()
        || pg_sys::bms_num_members((*baserel).lateral_relids) > 0
    {
        return;
    }
    let ris = items::<pg_sys::RestrictInfo>((*baserel).baserestrictinfo);
    if ris.is_empty() || ris.iter().any(|ri| (**ri).pseudoconstant) || ris.iter().all(|ri| framework_takes((**ri).clause as _)) {
        return;
    }
    let Some(rel) = describe(root, baserel) else { return };
    let dp = Dp { root, relids: (*baserel).relids, aggregates: false };
    for e in items::<pg_sys::Node>((*(*baserel).reltarget).exprs) {
        if !is_a(e, pg_sys::NodeTag::T_Var) || dp.expr(e).is_none() {
            return;
        }
    }
    let sql = select_sql(&[COLS.to_string()], &rel.from, &rel.conds);
    let pathkeys = (*root).query_pathkeys;
    // below the framework's (startup + rows): fewer rows cross the wire, none are filtered here
    add_paths(
        root,
        baserel,
        ptr::null_mut(),
        &sql,
        0,
        (*baserel).serverid,
        (*baserel).relids,
        (*baserel).rows,
        sort_keys(&dp, pathkeys),
        pathkeys,
        limit_rows(root, baserel, false),
        |rows| 0.25 + 0.5 * rows,
    );
}

#[pg_guard]
unsafe extern "C-unwind" fn get_join_paths(
    root: *mut pg_sys::PlannerInfo,
    joinrel: *mut pg_sys::RelOptInfo,
    outerrel: *mut pg_sys::RelOptInfo,
    innerrel: *mut pg_sys::RelOptInfo,
    jointype: pg_sys::JoinType::Type,
    extra: *mut pg_sys::JoinPathExtraData,
) {
    // called once per (outer, inner) split of the same joinrel: the first that works decides
    if !PUSHDOWN.get() || !(*joinrel).fdw_private.is_null() {
        return;
    }
    let parse = (*root).parse;
    if (*parse).commandType != pg_sys::CmdType::CMD_SELECT
        || !(*root).rowMarks.is_null()
        || pg_sys::bms_num_members((*joinrel).lateral_relids) > 0
    {
        return;
    }
    let (Some(o), Some(i)) = (describe(root, outerrel), describe(root, innerrel)) else { return };
    let dp = Dp { root, relids: (*joinrel).relids, aggregates: false };

    let outer_join = jointype != pg_sys::JoinType::JOIN_INNER;
    let semi = jointype == pg_sys::JoinType::JOIN_SEMI || jointype == pg_sys::JoinType::JOIN_ANTI;
    let mut on = Vec::new();
    let mut wh = Vec::new();
    for ri in items::<pg_sys::RestrictInfo>((*extra).restrictlist) {
        if (*ri).pseudoconstant {
            return;
        }
        let Some(sql) = dp.expr((*ri).clause as _) else { return };
        let pushed = (*ri).is_pushed_down || !pg_sys::bms_is_subset((*ri).required_relids, (*joinrel).relids);
        // semi/anti: whatever looks at the inner side is the EXISTS condition — also the
        // equalities PostgreSQL derives from equivalence classes, which come marked "pushed down"
        if semi {
            if pg_sys::bms_overlap((*ri).clause_relids, (*innerrel).relids) {
                on.push(sql);
            } else {
                wh.push(sql);
            }
        } else if outer_join && pushed {
            wh.push(sql);
        } else {
            on.push(sql);
        }
    }
    // EXISTS / IN (subquery) arrive as a semi join, NOT EXISTS as an anti join: the outer rows
    // with (or without) a match. Said as a correlated [NOT] EXISTS — Databricks plans that as a
    // semi/anti join itself. The inner side's columns are not visible above, so none may be needed.
    if semi {
        for e in items::<pg_sys::Node>((*(*joinrel).reltarget).exprs) {
            if !is_a(e, pg_sys::NodeTag::T_Var) || pg_sys::bms_is_member((*(e as *mut pg_sys::Var)).varno, (*innerrel).relids) {
                return;
            }
        }
        let mut inside = on;
        inside.extend(i.conds);
        let not = if jointype == pg_sys::JoinType::JOIN_ANTI { "NOT " } else { "" };
        let inner_from = if i.is_join { format!("({})", i.from) } else { i.from };
        let inside_sql = if inside.is_empty() { "TRUE".to_string() } else { inside.join(" AND ") };
        let mut conds = o.conds;
        conds.extend(wh);
        conds.push(format!("({not}EXISTS (SELECT 1 FROM {inner_from} WHERE {inside_sql}))"));
        let rel = Rel { from: o.from, conds, is_join: true };
        return finish_join(root, joinrel, outerrel, innerrel, &dp, rel);
    }
    let kw = match jointype {
        pg_sys::JoinType::JOIN_INNER => {
            wh.extend(o.conds);
            wh.extend(i.conds);
            "JOIN"
        }
        // filters on the nullable side go into ON (same as filtering it first); on the
        // preserved side, into WHERE
        pg_sys::JoinType::JOIN_LEFT => {
            wh.extend(o.conds);
            on.extend(i.conds);
            "LEFT JOIN"
        }
        pg_sys::JoinType::JOIN_RIGHT => {
            on.extend(o.conds);
            wh.extend(i.conds);
            "RIGHT JOIN"
        }
        pg_sys::JoinType::JOIN_FULL if o.conds.is_empty() && i.conds.is_empty() => "FULL JOIN",
        _ => return,
    };
    let inner_from = if i.is_join { format!("({})", i.from) } else { i.from };
    let on_sql = if on.is_empty() { "TRUE".to_string() } else { on.join(" AND ") };
    let rel = Rel { from: format!("{} {kw} {inner_from} ON {on_sql}", o.from), conds: wh, is_join: true };
    finish_join(root, joinrel, outerrel, innerrel, &dp, rel)
}

/// The paths for a join we can say as `rel`.
unsafe fn finish_join(
    root: *mut pg_sys::PlannerInfo,
    joinrel: *mut pg_sys::RelOptInfo,
    outerrel: *mut pg_sys::RelOptInfo,
    innerrel: *mut pg_sys::RelOptInfo,
    dp: &Dp,
    rel: Rel,
) {

    // what the join hands up: plain columns only
    let mut cols = Vec::new();
    for e in items::<pg_sys::Node>((*(*joinrel).reltarget).exprs) {
        if !is_a(e, pg_sys::NodeTag::T_Var) {
            return;
        }
        let Some(c) = dp.expr(e) else { return };
        cols.push(c);
    }
    let sql = select_sql(&cols, &rel.from, &rel.conds);
    (*joinrel).fdw_private = PgMemoryContexts::CurrentMemoryContext.leak_and_drop_on_delete(rel) as *mut c_void;

    // Fetching the joined rows is cheaper than fetching both inputs (what every local join of
    // the two scans costs at least), so price it below that.
    let inputs = (*outerrel).rows + (*innerrel).rows;
    let pathkeys = (*root).query_pathkeys;
    add_paths(
        root,
        joinrel,
        ptr::null_mut(),
        &sql,
        cols.len(),
        (*joinrel).serverid,
        (*joinrel).relids,
        (*joinrel).rows,
        sort_keys(dp, pathkeys),
        pathkeys,
        limit_rows(root, joinrel, false),
        |rows| 1.0 + 0.5 * rows.min(inputs),
    );
}

#[pg_guard]
unsafe extern "C-unwind" fn get_upper_paths(
    root: *mut pg_sys::PlannerInfo,
    stage: pg_sys::UpperRelationKind::Type,
    input_rel: *mut pg_sys::RelOptInfo,
    output_rel: *mut pg_sys::RelOptInfo,
    extra: *mut c_void,
) {
    if (*input_rel).reloptkind != pg_sys::RelOptKind::RELOPT_JOINREL {
        // single tables: the framework's aggregate pushdown
        if let Some(f) = orig().upper {
            f(root, stage, input_rel, output_rel, extra);
        }
        return;
    }
    let j = (*input_rel).fdw_private as *const Rel;
    if stage != pg_sys::UpperRelationKind::UPPERREL_GROUP_AGG || j.is_null() || !(*output_rel).fdw_private.is_null() || extra.is_null() {
        return;
    }
    let parse = (*root).parse;
    let ex = extra as *mut pg_sys::GroupPathExtraData;
    if !(*parse).groupingSets.is_null()
        || (*parse).hasTargetSRFs
        || (*ex).patype != pg_sys::PartitionwiseAggregateType::PARTITIONWISE_AGGREGATE_NONE
    {
        return;
    }
    let dp = Dp { root, relids: (*input_rel).relids, aggregates: true };
    let Some(cols) = dp.all((*(*output_rel).reltarget).exprs) else { return };

    let tlist = if (*root).processed_tlist.is_null() { (*parse).targetList } else { (*root).processed_tlist };
    let mut group = Vec::new();
    for sgc in items::<pg_sys::SortGroupClause>((*parse).groupClause) {
        let Some(tle) = items::<pg_sys::TargetEntry>(tlist).into_iter().find(|t| (**t).ressortgroupref == (*sgc).tleSortGroupRef)
        else {
            return;
        };
        let Some(g) = dp.expr((*tle).expr as _) else { return };
        group.push(g);
    }
    let mut having = Vec::new();
    let hq = (*ex).havingQual;
    if !hq.is_null() {
        let parts = if is_a(hq, pg_sys::NodeTag::T_List) { items::<pg_sys::Node>(hq as _) } else { vec![hq] };
        for p in parts {
            let Some(h) = dp.expr(p) else { return };
            having.push(h);
        }
    }

    let mut sql = select_sql(&cols, &(*j).from, &(*j).conds);
    if !group.is_empty() {
        sql.push_str(&format!(" GROUP BY {}", group.join(", ")));
    }
    if !having.is_empty() {
        sql.push_str(&format!(" HAVING {}", having.join(" AND ")));
    }
    (*output_rel).fdw_private = j as *mut c_void; // marks "done"; read by nobody

    // what the query still wants after grouping: its ORDER BY (window functions or DISTINCT
    // first would need other orders — then only the unsorted path)
    let pathkeys = if (*parse).hasWindowFuncs || !(*parse).distinctClause.is_null() { ptr::null_mut() } else { (*root).sort_pathkeys };
    let rows = if group.is_empty() { 1.0 } else { ((*input_rel).rows * 0.1).max(1.0) };
    add_paths(
        root,
        output_rel,
        (*output_rel).reltarget,
        &sql,
        cols.len(),
        (*input_rel).serverid,
        (*input_rel).relids,
        rows,
        sort_keys(&dp, pathkeys),
        pathkeys,
        if pathkeys.is_null() && !(*root).sort_pathkeys.is_null() { None } else { limit_rows(root, output_rel, true) },
        |rows| 1.0 + rows * 0.01,
    );
}

#[pg_guard]
unsafe extern "C-unwind" fn get_plan(
    root: *mut pg_sys::PlannerInfo,
    rel: *mut pg_sys::RelOptInfo,
    foreigntableid: pg_sys::Oid,
    best_path: *mut pg_sys::ForeignPath,
    tlist: *mut pg_sys::List,
    scan_clauses: *mut pg_sys::List,
    outer_plan: *mut pg_sys::Plan,
) -> *mut pg_sys::ForeignScan {
    let fdw_private = (*best_path).fdw_private;
    let Some(p) = read_private(fdw_private) else {
        return orig().plan.expect("GetForeignPlan")(root, rel, foreigntableid, best_path, tlist, scan_clauses, outer_plan);
    };
    // The base tables inside are not scanned on their own: free what planning left on them.
    for rti in &p.relids {
        let base = *(*root).simple_rel_array.add(*rti as usize);
        supabase_wrappers::release_rel_state::<DbxError, DatabricksFdw>(base);
    }
    // One table with its whole WHERE sent (get_paths): the columns are those the plan above
    // reads — the tlist PostgreSQL hands us may be the table's full row or computed values.
    if (*rel).reloptkind == pg_sys::RelOptKind::RELOPT_BASEREL {
        // PostgreSQL may hand a scan the table's whole row ("physical tlist": only plain
        // columns, no sort labels) to save a projection. Remotely that is every column over
        // the wire; the path's target is what the plan above reads.
        let tles = items::<pg_sys::TargetEntry>(tlist);
        let target = (*(*best_path).path.pathtarget).exprs;
        let physical = tles.iter().all(|t| is_a((**t).expr as _, pg_sys::NodeTag::T_Var))
            && tles.len() > items::<pg_sys::Node>(target).len();
        let tlist = if physical {
            let narrow = pg_sys::add_to_flat_tlist(ptr::null_mut(), target);
            // keep the GROUP BY / ORDER BY labels the planner put on the full row
            for t in items::<pg_sys::TargetEntry>(narrow) {
                if let Some(old) = tles.iter().find(|o| pg_sys::equal((*(**o)).expr as _, (*t).expr as _)) {
                    (*t).ressortgroupref = (*(*old)).ressortgroupref;
                }
            }
            narrow
        } else {
            tlist
        };
        let flags = pg_sys::PVC_RECURSE_AGGREGATES | pg_sys::PVC_RECURSE_WINDOWFUNCS | pg_sys::PVC_RECURSE_PLACEHOLDERS;
        let vars = pg_sys::pull_var_clause(tlist as *mut pg_sys::Node, flags as i32);
        let scan_tlist = pg_sys::add_to_flat_tlist(ptr::null_mut(), vars);
        let dp = Dp { root, relids: (*rel).relids, aggregates: false };
        let mut cols = Vec::new();
        for tle in items::<pg_sys::TargetEntry>(scan_tlist) {
            match dp.expr((*tle).expr as _) {
                Some(c) => cols.push(c),
                None => pgrx::error!("databricks_fdw: cannot send a column of the pushed-down scan"),
            }
        }
        let list = if cols.is_empty() { "NULL".to_string() } else { cols.join(", ") };
        let sql = p.sql.replacen(COLS, &list, 1);
        let private = make_private(&sql, p.server, cols.len(), (*rel).relids);
        return pg_sys::make_foreignscan(tlist, ptr::null_mut(), 0, param_exprs(&sql), private, scan_tlist, ptr::null_mut(), outer_plan);
    }
    // The scan's row is the target the remote SELECT was written from, kept with the path. Not the
    // path's target of now, nor rel->reltarget: PostgreSQL replaces both (with the final target, or
    // one whose computed columns wait for the LIMIT) — another number of columns, or the same
    // number of others, each value then in the wrong one. No column at all is a row too: `SELECT 1
    // FROM a JOIN b …`, or an EXISTS of them.
    let consts = 4 + p.relids.len() as i32;
    let row = if (*fdw_private).length > consts { pg_sys::list_nth(fdw_private, consts) as *mut pg_sys::List } else { ptr::null_mut() };
    if items::<pg_sys::Node>(row).len() != p.ncols {
        pgrx::error!("databricks_fdw: pushed-down scan lists {} columns, not {}", p.ncols, items::<pg_sys::Node>(row).len());
    }
    let private = pg_sys::list_truncate(pg_sys::list_copy(fdw_private), consts);
    pg_sys::make_foreignscan(tlist, ptr::null_mut(), 0, param_exprs(&p.sql), private, row, ptr::null_mut(), outer_plan)
}

// ------------------------------------------------------------------------------------------- execution
struct Scan {
    fdw: DatabricksFdw,
    sql: String,
    /// The parameters in `sql`, with their types.
    params: Vec<(*mut pg_sys::ExprState, pg_sys::Oid)>,
    /// Whether the statement still has to be sent: one with parameters waits for the first row
    /// asked for, when their values are known.
    waiting: bool,
    natts: usize,
    values: Vec<pg_sys::Datum>,
    nulls: Vec<bool>,
    row_ctx: pg_sys::MemoryContext,
}

impl Scan {
    /// The remote SQL with the parameters' values of now.
    unsafe fn sql_now(&self, node: *mut pg_sys::ForeignScanState) -> String {
        if self.params.is_empty() {
            return self.sql.clone();
        }
        let econtext = (*node).ss.ps.ps_ExprContext;
        let mut out = String::with_capacity(self.sql.len());
        for (n, piece) in param_pieces(&self.sql).into_iter().enumerate() {
            if n % 2 == 0 {
                out.push_str(piece);
                continue;
            }
            let (state, typ) = self.params[n / 2];
            let mut null = false;
            // the values are read here and now, in the memory of one row
            let text = PgMemoryContexts::For((*econtext).ecxt_per_tuple_memory).switch_to(|_| {
                let v = (*state).evalfunc.expect("evalfunc")(state, econtext, &mut null);
                if pg_sys::get_element_type(typ) != pg_sys::InvalidOid {
                    in_list((!null).then_some(v), typ)
                } else if null {
                    Some("NULL".into())
                } else {
                    Cell::from_polymorphic_datum(v, false, typ).as_ref().and_then(literal)
                }
            });
            let Some(text) = text else { pgrx::error!("databricks_fdw: a value of the query cannot be sent to the warehouse") };
            out.push_str(&text);
        }
        pg_sys::MemoryContextReset((*econtext).ecxt_per_tuple_memory);
        out
    }

    unsafe fn send(&mut self, node: *mut pg_sys::ForeignScanState) {
        self.waiting = false;
        let sql = self.sql_now(node);
        if let Err(e) = self.fdw.run(sql, false) {
            fail(e);
        }
    }
}

unsafe fn ours(node: *mut pg_sys::ForeignScanState) -> bool {
    is_ours((*((*node).ss.ps.plan as *mut pg_sys::ForeignScan)).fdw_private)
}

fn fail(e: DbxError) -> ! {
    pgrx::error!("databricks_fdw {e}")
}

#[pg_guard]
unsafe extern "C-unwind" fn begin_scan(node: *mut pg_sys::ForeignScanState, eflags: std::ffi::c_int) {
    let plan = (*node).ss.ps.plan as *mut pg_sys::ForeignScan;
    let Some(p) = read_private((*plan).fdw_private) else {
        return orig().begin.expect("BeginForeignScan")(node, eflags);
    };
    let fs = pg_sys::GetForeignServer(p.server);
    let s = |c: *mut std::ffi::c_char| (!c.is_null()).then(|| CStr::from_ptr(c).to_string_lossy().into_owned());
    let server = ForeignServer {
        server_oid: p.server,
        server_name: s((*fs).servername).unwrap_or_default(),
        server_type: s((*fs).servertype),
        server_version: s((*fs).serverversion),
        options: defelems((*fs).options),
    };
    let mut fdw = DatabricksFdw::new(server).unwrap_or_else(|e| fail(e));
    let desc = (*(*node).ss.ss_ScanTupleSlot).tts_tupleDescriptor;
    let natts = (*desc).natts as usize;
    let attrs = (*desc).attrs.as_slice(natts);
    fdw.cols = attrs.iter().enumerate().map(|(n, a)| (format!("c{}", n + 1), a.atttypid)).collect();
    let row_ctx = pg_sys::AllocSetContextCreateExtended(
        pg_sys::CurrentMemoryContext,
        c"databricks_fdw pushdown row".as_ptr(),
        pg_sys::ALLOCSET_DEFAULT_MINSIZE as usize,
        pg_sys::ALLOCSET_DEFAULT_INITSIZE as usize,
        pg_sys::ALLOCSET_DEFAULT_MAXSIZE as usize,
    );
    // Lives in the query's memory: freed with it, also when the query fails half-way.
    let states = pg_sys::ExecInitExprList((*plan).fdw_exprs, node as *mut pg_sys::PlanState);
    let params = items::<pg_sys::ExprState>(states)
        .into_iter()
        .zip(items::<pg_sys::Node>((*plan).fdw_exprs))
        .map(|(s, e)| (s, pg_sys::exprType(e)))
        .collect::<Vec<_>>();
    let scan = PgMemoryContexts::CurrentMemoryContext.leak_and_drop_on_delete(Scan {
        fdw,
        sql: p.sql,
        waiting: !params.is_empty(),
        params,
        natts,
        values: vec![pg_sys::Datum::from(0usize); natts],
        nulls: vec![true; natts],
        row_ctx,
    });
    if eflags & pg_sys::EXEC_FLAG_EXPLAIN_ONLY as std::ffi::c_int == 0 && !(*scan).waiting {
        (*scan).send(node);
    }
    (*node).fdw_state = scan as *mut c_void;
}

#[pg_guard]
unsafe extern "C-unwind" fn iterate_scan(node: *mut pg_sys::ForeignScanState) -> *mut pg_sys::TupleTableSlot {
    if !ours(node) {
        return orig().iter.expect("IterateForeignScan")(node);
    }
    let scan = &mut *((*node).fdw_state as *mut Scan);
    if scan.waiting {
        scan.send(node);
    }
    let slot = (*node).ss.ss_ScanTupleSlot;
    if let Some(clear) = (*(*slot).tts_ops).clear {
        clear(slot);
    }
    let mut row = Row::new();
    match scan.fdw.iter_scan(&mut row) {
        Err(e) => fail(e),
        Ok(None) => return slot,
        Ok(Some(())) => {}
    }
    pg_sys::MemoryContextReset(scan.row_ctx);
    PgMemoryContexts::For(scan.row_ctx).switch_to(|_| {
        for n in 0..scan.natts {
            match row.cells.get_mut(n).and_then(|c| c.take()).and_then(|c| c.into_datum()) {
                Some(d) => {
                    scan.values[n] = d;
                    scan.nulls[n] = false;
                }
                None => scan.nulls[n] = true,
            }
        }
    });
    // the slot (heap-tuple ops: scanrelid 0) owns the tuple, formed in its own context
    let desc = (*slot).tts_tupleDescriptor;
    let tuple = PgMemoryContexts::For((*slot).tts_mcxt)
        .switch_to(|_| pg_sys::heap_form_tuple(desc, scan.values.as_mut_ptr(), scan.nulls.as_mut_ptr()));
    pg_sys::ExecStoreHeapTuple(tuple, slot, true);
    slot
}

#[pg_guard]
unsafe extern "C-unwind" fn rescan_scan(node: *mut pg_sys::ForeignScanState) {
    if !ours(node) {
        return orig().rescan.expect("ReScanForeignScan")(node);
    }
    let scan = &mut *((*node).fdw_state as *mut Scan);
    if scan.params.is_empty() {
        scan.send(node);
    } else {
        scan.waiting = true;
    }
}

#[pg_guard]
unsafe extern "C-unwind" fn end_scan(node: *mut pg_sys::ForeignScanState) {
    if !ours(node) {
        return orig().end.expect("EndForeignScan")(node);
    }
    let state = (*node).fdw_state as *mut Scan;
    if !state.is_null() {
        // the rows still buffered go now; the state itself goes with the query's memory
        (*state).fdw.buf.clear();
        (*state).fdw.next = None;
    }
}

#[pg_guard]
unsafe extern "C-unwind" fn explain_scan(node: *mut pg_sys::ForeignScanState, es: *mut pg_sys::ExplainState) {
    if !ours(node) {
        if let Some(f) = orig().explain {
            f(node, es);
        }
        return;
    }
    let state = (*node).fdw_state as *mut Scan;
    if state.is_null() {
        return;
    }
    // a parameter as what it is here: a value put in when the scan starts
    let shown: String = param_pieces(&(*state).sql)
        .into_iter()
        .enumerate()
        .map(|(n, p)| if n % 2 == 0 { p.to_string() } else { format!("${}", n / 2 + 1) })
        .collect();
    let sql = CString::new(shown).unwrap_or_default();
    pg_sys::ExplainPropertyText(c"Remote SQL".as_ptr(), sql.as_ptr(), es);
}
