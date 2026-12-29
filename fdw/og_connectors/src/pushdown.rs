//! Join pushdown — and GROUP BY / aggregates / ORDER BY / LIMIT over a pushed join — for the SQL
//! sources (MySQL/MariaDB, SQL Server, SQLite, Snowflake, BigQuery). Ported from databricks_fdw's
//! `pushdown.rs`, made generic over each source's `Dialect`.
//!
//! supabase-wrappers plans one foreign table at a time, so a join of two tables of one server
//! fetched both (filtered per table) and joined them in PostgreSQL. PostgreSQL offers the join to
//! the FDW (`GetForeignJoinPaths`) when both sides live on the same foreign server and user
//! mapping; we answer with one remote statement:
//!
//! ```text
//! SELECT r1.`a`, r2.`b` FROM `db`.`t1` r1 JOIN `db`.`t2` r2 ON (r1.`k` = r2.`k`) WHERE …
//! ```
//!
//! PostgreSQL does not re-check a pushed join, so only what the source answers exactly as
//! PostgreSQL would is pushed; anything else leaves the whole join to PostgreSQL as before — the
//! answer never depends on this module, only the transfer does:
//! - comparisons between values of one kind (integers with numerics), never text ordering;
//! - text equality through `Dialect::text_eq` (MySQL's and SQL Server's usual collations ignore
//!   case and trailing spaces: there it is an exact byte comparison), `LIKE` only where exact;
//! - IN lists, AND/OR/NOT, IS [NOT] NULL, widening integer casts; no arithmetic or functions;
//! - COUNT/SUM/AVG/MIN/MAX as `Dialect::aggregate` writes them (it refuses what would differ),
//!   no MIN/MAX of text, no GROUP BY / DISTINCT on text where text is not exact;
//! - ORDER BY of numbers, dates and timestamps only (text order is the collation's, NaN differs).
//!
//! The framework's own callbacks still plan and run single-table scans; our dispatchers
//! recognise our plans by their `fdw_private` (first element a text constant; the framework's
//! starts with an int4) and hand everything else on. `SET og_connectors.pushdown = off` turns it
//! off (the reference to compare against).

use crate::core::*;
use crate::sql::{Dialect, Source};
use pgrx::pg_sys;
use pgrx::prelude::*;
use pgrx::{AllocatedByRust, IntoDatum, PgMemoryContexts};
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::{c_void, CStr, CString};
use std::marker::PhantomData;
use std::ptr;
use std::sync::OnceLock;
use supabase_wrappers::interface::Aggregate;
use supabase_wrappers::prelude::*;

const MARK: &str = "og_connectors:pushdown";

/// `og_connectors.pushdown` (default on): off plans every table on its own again.
pub static PUSHDOWN: pgrx::GucSetting<bool> = pgrx::GucSetting::<bool>::new(true);

pub fn define_gucs() {
    pgrx::GucRegistry::define_bool_guc(
        c"og_connectors.pushdown",
        c"Send joins (and GROUP BY/ORDER BY/LIMIT over them) of one SQL source as one remote statement.",
        c"Off: each table is fetched on its own and joined in PostgreSQL.",
        &PUSHDOWN,
        pgrx::GucContext::Userset,
        pgrx::GucFlags::default(),
    );
}

/// The framework's callbacks we stand in front of.
#[derive(Clone, Copy)]
pub struct Orig {
    plan: pg_sys::GetForeignPlan_function,
    upper: pg_sys::GetForeignUpperPaths_function,
    begin: pg_sys::BeginForeignScan_function,
    iter: pg_sys::IterateForeignScan_function,
    rescan: pg_sys::ReScanForeignScan_function,
    end: pg_sys::EndForeignScan_function,
    explain: pg_sys::ExplainForeignScan_function,
}

/// A wrapper whose joins can be pushed: its source, and a place for the framework's callbacks
/// (one per wrapper — `sql_fdw_impl!` gives each its own).
pub trait Pushdown: ForeignDataWrapper<OgError> + 'static {
    type S: Source + 'static;
    fn orig_cell() -> &'static OnceLock<Orig>;
}

type Dl<P> = <<P as Pushdown>::S as Source>::D;

fn orig<P: Pushdown>() -> &'static Orig {
    P::orig_cell().get().expect("og_connectors: pushdown callbacks not installed")
}

pub fn install<P: Pushdown>(r: &mut supabase_wrappers::FdwRoutine<AllocatedByRust>) {
    if !<Dl<P> as Dialect>::JOIN {
        return;
    }
    let _ = P::orig_cell().set(Orig {
        plan: r.GetForeignPlan,
        upper: r.GetForeignUpperPaths,
        begin: r.BeginForeignScan,
        iter: r.IterateForeignScan,
        rescan: r.ReScanForeignScan,
        end: r.EndForeignScan,
        explain: r.ExplainForeignScan,
    });
    r.GetForeignJoinPaths = Some(get_join_paths::<P>);
    r.GetForeignUpperPaths = Some(get_upper_paths::<P>);
    r.GetForeignPlan = Some(get_plan::<P>);
    r.BeginForeignScan = Some(begin_scan::<P>);
    r.IterateForeignScan = Some(iterate_scan::<P>);
    r.ReScanForeignScan = Some(rescan_scan::<P>);
    r.EndForeignScan = Some(end_scan::<P>);
    r.ExplainForeignScan = Some(explain_scan::<P>);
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

unsafe fn defelems(list: *mut pg_sys::List) -> HashMap<String, String> {
    let mut out = HashMap::new();
    for def in items::<pg_sys::DefElem>(list) {
        let name = CStr::from_ptr((*def).defname).to_string_lossy().into_owned();
        let val = CStr::from_ptr(pg_sys::defGetString(def)).to_string_lossy().into_owned();
        out.insert(name, val);
    }
    out
}

unsafe fn strip(mut n: *mut pg_sys::Node) -> *mut pg_sys::Node {
    while is_a(n, pg_sys::NodeTag::T_RelabelType) {
        n = (*(n as *mut pg_sys::RelabelType)).arg as _;
    }
    n
}

// ------------------------------------------------------------------------------------------- types
/// What a value is, for "is this comparison the same at the source".
#[derive(Clone, Copy, PartialEq, Debug)]
enum Kind {
    Int,
    Numeric,
    F4,
    F8,
    Text,
    Date,
    Ts,
    Tstz,
    Uuid,
    Bool,
    Other,
}

fn kind(oid: pg_sys::Oid) -> Kind {
    match oid {
        pg_sys::INT2OID | pg_sys::INT4OID | pg_sys::INT8OID => Kind::Int,
        pg_sys::NUMERICOID => Kind::Numeric,
        pg_sys::FLOAT4OID => Kind::F4,
        pg_sys::FLOAT8OID => Kind::F8,
        // not bpchar: PostgreSQL ignores its trailing spaces, sources differ
        pg_sys::TEXTOID | pg_sys::VARCHAROID => Kind::Text,
        pg_sys::DATEOID => Kind::Date,
        pg_sys::TIMESTAMPOID => Kind::Ts,
        pg_sys::TIMESTAMPTZOID => Kind::Tstz,
        pg_sys::UUIDOID => Kind::Uuid,
        pg_sys::BOOLOID => Kind::Bool,
        _ => Kind::Other,
    }
}

fn int_rank(oid: pg_sys::Oid) -> u8 {
    match oid {
        pg_sys::INT2OID => 1,
        pg_sys::INT4OID => 2,
        pg_sys::INT8OID => 3,
        _ => 0,
    }
}

/// The kind two values are compared as, when the source compares them as PostgreSQL does.
fn compared_as<D: Dialect>(a: pg_sys::Oid, b: pg_sys::Oid) -> Option<Kind> {
    if !D::type_exact(a) || !D::type_exact(b) {
        return None;
    }
    let k = match (kind(a), kind(b)) {
        (Kind::Other, _) | (_, Kind::Other) => return None,
        (Kind::Int, Kind::Numeric) | (Kind::Numeric, Kind::Int) => Kind::Numeric,
        (x, y) if x == y => x,
        _ => return None,
    };
    (k != Kind::Bool || D::BOOL_VALUES).then_some(k)
}

// ------------------------------------------------------------------------------------------- deparse
/// Renders planner expressions over the base rels in `relids` in the source's SQL, each column
/// as `r<rti>.<col>`. `None` means "not something we can say exactly" — the caller then does not
/// push down at all.
struct Dp<D> {
    root: *mut pg_sys::PlannerInfo,
    relids: pg_sys::Relids,
    aggregates: bool,
    names: RefCell<HashMap<u32, Names>>,
    _d: PhantomData<D>,
}

const COMPARE: &[&str] = &["=", "<>", "<", ">", "<=", ">="];

impl<D: Dialect> Dp<D> {
    fn new(root: *mut pg_sys::PlannerInfo, relids: pg_sys::Relids, aggregates: bool) -> Self {
        Dp { root, relids, aggregates, names: RefCell::new(HashMap::new()), _d: PhantomData }
    }

    /// A column of a base rel inside: any type (it is only passed along or tested for NULL).
    unsafe fn var(&self, v: *mut pg_sys::Var) -> Option<String> {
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
        let local = CStr::from_ptr(name).to_string_lossy().into_owned();
        let relid = (*rte).relid;
        let mut names = self.names.borrow_mut();
        let n = names.entry(relid.to_u32()).or_insert_with(|| {
            let mut o = HashMap::new();
            o.insert("wrappers.ftable_oid".to_string(), relid.to_u32().to_string());
            remote_columns(&o)
        });
        if !n.pushable(&local) {
            return None;
        }
        Some(format!("r{}.{}", (*v).varno, D::ident(&n.of(&local))))
    }

    /// A value: column, constant, widening integer cast of one, or (above a join) an aggregate.
    unsafe fn value(&self, node: *mut pg_sys::Node) -> Option<String> {
        if node.is_null() {
            return None;
        }
        match (*node).type_ {
            pg_sys::NodeTag::T_Var => self.var(node as _),
            pg_sys::NodeTag::T_Const => {
                let c = node as *mut pg_sys::Const;
                if (*c).constisnull {
                    return Some("NULL".into());
                }
                if (*c).consttype == pg_sys::BOOLOID && !D::BOOL_VALUES {
                    return None;
                }
                let cell = Cell::from_polymorphic_datum((*c).constvalue, false, (*c).consttype)?;
                if !D::comparable(&cell) {
                    return None;
                }
                D::literal(&cell)
            }
            pg_sys::NodeTag::T_RelabelType => self.value((*(node as *mut pg_sys::RelabelType)).arg as _),
            pg_sys::NodeTag::T_FuncExpr => {
                // casts that cannot change a value: integer widening, integer → numeric — said
                // as the value itself (sources compare integers with decimals exactly)
                let f = node as *mut pg_sys::FuncExpr;
                let args = items::<pg_sys::Node>((*f).args);
                if args.len() != 1
                    || ((*f).funcformat != pg_sys::CoercionForm::COERCE_IMPLICIT_CAST
                        && (*f).funcformat != pg_sys::CoercionForm::COERCE_EXPLICIT_CAST)
                {
                    return None;
                }
                let from = pg_sys::exprType(args[0]);
                let to = (*f).funcresulttype;
                let widening = int_rank(from) > 0 && (int_rank(from) < int_rank(to) || to == pg_sys::NUMERICOID);
                if !widening {
                    return None;
                }
                self.value(args[0])
            }
            pg_sys::NodeTag::T_Aggref if self.aggregates => self.aggregate(node as _),
            _ => None,
        }
    }

    unsafe fn aggregate(&self, a: *mut pg_sys::Aggref) -> Option<String> {
        if (*a).aggfnoid.to_u32() >= pg_sys::FirstNormalObjectId
            || !(*a).aggorder.is_null()
            || !(*a).aggfilter.is_null()
            || !(*a).aggdirectargs.is_null()
            || (*a).aggvariadic
            || (*a).aggkind != b'n' as std::ffi::c_char
            || (*a).aggsplit != pg_sys::AggSplit::AGGSPLIT_SIMPLE
            || !D::AGGREGATE
        {
            return None;
        }
        let name = pg_sys::get_func_name((*a).aggfnoid);
        if name.is_null() {
            return None;
        }
        let distinct = !(*a).aggdistinct.is_null();
        let mut agg = Aggregate {
            kind: AggregateKind::Count,
            column: None,
            distinct,
            alias: String::new(),
            type_oid: (*a).aggtype,
        };
        if (*a).aggstar {
            if CStr::from_ptr(name).to_bytes() != b"count" || distinct {
                return None;
            }
            return D::aggregate(&agg, "*");
        }
        agg.kind = match CStr::from_ptr(name).to_bytes() {
            b"count" => AggregateKind::CountColumn,
            b"sum" => AggregateKind::Sum,
            b"avg" => AggregateKind::Avg,
            b"min" => AggregateKind::Min,
            b"max" => AggregateKind::Max,
            _ => return None,
        };
        let args = items::<pg_sys::TargetEntry>((*a).args);
        if args.len() != 1 {
            return None;
        }
        let arg_node = (*args[0]).expr as *mut pg_sys::Node;
        let arg_type = pg_sys::exprType(arg_node);
        let k = kind(arg_type);
        // the count of non-NULLs is the same whatever the type; anything else looks at the values
        if !matches!(agg.kind, AggregateKind::CountColumn) || distinct {
            if k == Kind::Other || !D::type_exact(arg_type) || (k == Kind::Bool && !D::BOOL_VALUES) {
                return None;
            }
        }
        if k == Kind::Text && (matches!(agg.kind, AggregateKind::Min | AggregateKind::Max) || (distinct && !D::TEXT_EXACT)) {
            return None;
        }
        if distinct && !D::DISTINCT_EXACT {
            return None;
        }
        agg.column = Some(Column { name: String::new(), num: 0, type_oid: arg_type });
        let arg = self.value(arg_node)?;
        D::aggregate(&agg, &arg)
    }

    /// A condition: what a WHERE, ON or HAVING may hold.
    unsafe fn cond(&self, node: *mut pg_sys::Node) -> Option<String> {
        let node = strip(node);
        if node.is_null() {
            return None;
        }
        match (*node).type_ {
            pg_sys::NodeTag::T_Var | pg_sys::NodeTag::T_Const => {
                // a boolean column or constant standing as the condition
                (pg_sys::exprType(node) == pg_sys::BOOLOID && D::BOOL_VALUES && D::type_exact(pg_sys::BOOLOID))
                    .then(|| self.value(node))
                    .flatten()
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
                let (ta, tb) = (pg_sys::exprType(args[0]), pg_sys::exprType(args[1]));
                if COMPARE.contains(&op.as_str()) {
                    let k = compared_as::<D>(ta, tb)?;
                    let (a, b) = (self.value(args[0])?, self.value(args[1])?);
                    return match (k, op.as_str()) {
                        (Kind::Text, "=") => D::text_eq(&a, &b),
                        (Kind::Text, "<>") => Some(format!("(NOT {})", D::text_eq(&a, &b)?)),
                        // text orders by the source's collation; uuids order differently in SQL Server
                        (Kind::Text | Kind::Uuid | Kind::Bool, _) if op != "=" && op != "<>" => None,
                        _ => Some(format!("({a} {op} {b})")),
                    };
                }
                if op == "~~" || op == "!~~" {
                    // LIKE where the source's is PostgreSQL's
                    if D::LIKE != Some(true) || !D::TEXT_EXACT || kind(ta) != Kind::Text || kind(tb) != Kind::Text {
                        return None;
                    }
                    let p = strip(args[1]);
                    if !is_a(p, pg_sys::NodeTag::T_Const) {
                        return None;
                    }
                    let c = p as *mut pg_sys::Const;
                    let pat = String::from_datum((*c).constvalue, (*c).constisnull)?;
                    let escape = crate::sql::like_escape::<D>(&pat)?;
                    let not = if op == "!~~" { "NOT " } else { "" };
                    return Some(format!("({} {not}LIKE {}{escape})", self.value(args[0])?, self.value(args[1])?));
                }
                None
            }
            pg_sys::NodeTag::T_ScalarArrayOpExpr => {
                let s = node as *mut pg_sys::ScalarArrayOpExpr;
                let args = items::<pg_sys::Node>((*s).args);
                if !(*s).useOr || args.len() != 2 || (*s).opno.to_u32() >= pg_sys::FirstNormalObjectId {
                    return None;
                }
                let arr = strip(args[1]);
                if !is_a(arr, pg_sys::NodeTag::T_Const) {
                    return None;
                }
                let name = pg_sys::get_opname((*s).opno);
                if name.is_null() || CStr::from_ptr(name).to_bytes() != b"=" {
                    return None;
                }
                let c = arr as *mut pg_sys::Const;
                if (*c).constisnull {
                    return None;
                }
                let elem = pg_sys::get_element_type((*c).consttype);
                let k = compared_as::<D>(pg_sys::exprType(args[0]), elem)?;
                let cells = supabase_wrappers::qual::form_array_from_datum((*c).constvalue, false, (*c).consttype)?;
                if cells.is_empty() || !cells.iter().all(D::comparable) {
                    return None;
                }
                let vals: Vec<String> = cells.iter().map(D::literal).collect::<Option<_>>()?;
                let lhs = self.value(args[0])?;
                if k == Kind::Text && !D::TEXT_EXACT {
                    let ors: Vec<String> = vals.iter().map(|v| D::text_eq(&lhs, v)).collect::<Option<_>>()?;
                    return Some(format!("({})", ors.join(" OR ")));
                }
                Some(format!("({lhs} IN ({}))", vals.join(", ")))
            }
            pg_sys::NodeTag::T_BoolExpr => {
                let b = node as *mut pg_sys::BoolExpr;
                let parts: Vec<String> = items::<pg_sys::Node>((*b).args).into_iter().map(|n| self.cond(n)).collect::<Option<_>>()?;
                match (*b).boolop {
                    pg_sys::BoolExprType::AND_EXPR => Some(format!("({})", parts.join(" AND "))),
                    pg_sys::BoolExprType::OR_EXPR => Some(format!("({})", parts.join(" OR "))),
                    pg_sys::BoolExprType::NOT_EXPR if parts.len() == 1 => Some(format!("(NOT {})", parts[0])),
                    _ => None,
                }
            }
            pg_sys::NodeTag::T_NullTest => {
                let n = node as *mut pg_sys::NullTest;
                if (*n).argisrow {
                    return None;
                }
                let arg = self.value((*n).arg as _)?;
                Some(match (*n).nulltesttype {
                    pg_sys::NullTestType::IS_NULL => format!("({arg} IS NULL)"),
                    _ => format!("({arg} IS NOT NULL)"),
                })
            }
            _ => None,
        }
    }
}

// ------------------------------------------------------------------------------------------- join planning
/// A rel we can say as one FROM item. `conds` are filters still owed by it — placed by the join
/// above (WHERE, or the ON of an outer join when this rel is its nullable side).
struct Rel {
    from: String,
    conds: Vec<String>,
    is_join: bool,
}

unsafe fn describe<D: Dialect>(root: *mut pg_sys::PlannerInfo, rel: *mut pg_sys::RelOptInfo) -> Option<Rel> {
    match (*rel).reloptkind {
        pg_sys::RelOptKind::RELOPT_BASEREL => {
            let rti = (*rel).relid;
            let rte = pg_sys::planner_rt_fetch(rti, root);
            if rte.is_null() || (*rte).rtekind != pg_sys::RTEKind::RTE_RELATION {
                return None;
            }
            let ft = pg_sys::GetForeignTable((*rte).relid);
            let table = remote_table(&defelems((*ft).options)).ok()?;
            let dp = Dp::<D>::new(root, (*rel).relids, false);
            let mut conds = Vec::new();
            for ri in items::<pg_sys::RestrictInfo>((*rel).baserestrictinfo) {
                conds.push(dp.cond((*ri).clause as _)?);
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

fn select_sql<D: Dialect>(cols: &[String], from: &str, conds: &[String]) -> String {
    let list = if cols.is_empty() { D::NO_COLUMNS.to_string() } else { cols.join(", ") };
    let mut sql = format!("SELECT {list} FROM {from}");
    if !conds.is_empty() {
        sql.push_str(&format!(" WHERE {}", conds.join(" AND ")));
    }
    sql
}

/// ` ORDER BY …` for `pathkeys`, or `None` when a key cannot be said remotely or the source would
/// order it differently: numbers (not floats: NaN), dates and timestamps only. Empty list: "".
unsafe fn sort_keys<D: Dialect>(dp: &Dp<D>, pathkeys: *mut pg_sys::List) -> Option<String> {
    let mut keys = Vec::new();
    for pk in items::<pg_sys::PathKey>(pathkeys) {
        if !D::SORT {
            return None;
        }
        let ec = (*pk).pk_eclass;
        if (*ec).ec_has_volatile {
            return None;
        }
        let key = items::<pg_sys::EquivalenceMember>((*ec).ec_members).into_iter().find_map(|em| {
            if (*em).em_is_child || (*em).em_is_const || !pg_sys::bms_is_subset((*em).em_relids, dp.relids) {
                return None;
            }
            let t = pg_sys::exprType((*em).em_expr as _);
            if !matches!(kind(t), Kind::Int | Kind::Numeric | Kind::Date | Kind::Ts | Kind::Tstz) || !D::type_exact(t) {
                return None;
            }
            dp.value((*em).em_expr as _)
        })?;
        let desc = (*pk).pk_strategy == pg_sys::BTGreaterStrategyNumber as i32;
        keys.push(D::order_item(&key, desc, (*pk).pk_nulls_first));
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
/// (`pathkeys`) the source gives identically — the same SQL with ORDER BY (and LIMIT, when
/// `limit` is known), marked sorted.
#[allow(clippy::too_many_arguments)]
unsafe fn add_paths<D: Dialect>(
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
        let path = if upper_target.is_null() {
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
            add(D::limit(&format!("{base}{o}"), n), r, cost(r), pathkeys);
        }
        (Some(o), None) => {
            add(base.to_string(), rows, cost(rows), ptr::null_mut());
            // sorting remotely is not free: only worth it where the order is used
            add(format!("{base}{o}"), rows, cost(rows) * 1.05 + 1.0, pathkeys);
        }
        (None, Some(n)) if pathkeys.is_null() => {
            let r = rows.min(n as f64);
            add(D::limit(base, n), r, cost(r), ptr::null_mut());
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

/// Ours iff the list starts with a text constant (the framework's starts with an int4).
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

#[pg_guard]
unsafe extern "C-unwind" fn get_join_paths<P: Pushdown>(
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
    let (Some(o), Some(i)) = (describe::<Dl<P>>(root, outerrel), describe::<Dl<P>>(root, innerrel)) else { return };
    let dp = Dp::<Dl<P>>::new(root, (*joinrel).relids, false);

    let outer_join = jointype != pg_sys::JoinType::JOIN_INNER;
    let semi = jointype == pg_sys::JoinType::JOIN_SEMI || jointype == pg_sys::JoinType::JOIN_ANTI;
    let mut on = Vec::new();
    let mut wh = Vec::new();
    for ri in items::<pg_sys::RestrictInfo>((*extra).restrictlist) {
        if (*ri).pseudoconstant {
            return;
        }
        let Some(sql) = dp.cond((*ri).clause as _) else { return };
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
    let truth = <Dl<P> as Dialect>::TRUE_SQL;
    // EXISTS / IN (subquery) arrive as a semi join, NOT EXISTS as an anti join: said as a
    // correlated [NOT] EXISTS. The inner side's columns are not visible above, so none may be needed.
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
        let inside_sql = if inside.is_empty() { truth.to_string() } else { inside.join(" AND ") };
        let mut conds = o.conds;
        conds.extend(wh);
        conds.push(format!("({not}EXISTS (SELECT 1 FROM {inner_from} WHERE {inside_sql}))"));
        let rel = Rel { from: o.from, conds, is_join: true };
        return finish_join::<P>(root, joinrel, outerrel, innerrel, &dp, rel);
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
        pg_sys::JoinType::JOIN_FULL if <Dl<P> as Dialect>::FULL_JOIN && o.conds.is_empty() && i.conds.is_empty() => "FULL JOIN",
        _ => return,
    };
    let inner_from = if i.is_join { format!("({})", i.from) } else { i.from };
    let on_sql = if on.is_empty() { truth.to_string() } else { on.join(" AND ") };
    let rel = Rel { from: format!("{} {kw} {inner_from} ON {on_sql}", o.from), conds: wh, is_join: true };
    finish_join::<P>(root, joinrel, outerrel, innerrel, &dp, rel)
}

/// The paths for a join we can say as `rel`.
unsafe fn finish_join<P: Pushdown>(
    root: *mut pg_sys::PlannerInfo,
    joinrel: *mut pg_sys::RelOptInfo,
    outerrel: *mut pg_sys::RelOptInfo,
    innerrel: *mut pg_sys::RelOptInfo,
    dp: &Dp<Dl<P>>,
    rel: Rel,
) {
    // what the join hands up: plain columns only
    let mut cols = Vec::new();
    for e in items::<pg_sys::Node>((*(*joinrel).reltarget).exprs) {
        if !is_a(e, pg_sys::NodeTag::T_Var) {
            return;
        }
        let Some(c) = dp.var(e as _) else { return };
        cols.push(c);
    }
    let sql = select_sql::<Dl<P>>(&cols, &rel.from, &rel.conds);
    (*joinrel).fdw_private = PgMemoryContexts::CurrentMemoryContext.leak_and_drop_on_delete(rel) as *mut c_void;

    // Fetching the joined rows is cheaper than fetching both inputs (what every local join of
    // the two scans costs at least), so price it below that.
    let inputs = (*outerrel).rows + (*innerrel).rows;
    let pathkeys = (*root).query_pathkeys;
    add_paths::<Dl<P>>(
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
unsafe extern "C-unwind" fn get_upper_paths<P: Pushdown>(
    root: *mut pg_sys::PlannerInfo,
    stage: pg_sys::UpperRelationKind::Type,
    input_rel: *mut pg_sys::RelOptInfo,
    output_rel: *mut pg_sys::RelOptInfo,
    extra: *mut c_void,
) {
    if (*input_rel).reloptkind != pg_sys::RelOptKind::RELOPT_JOINREL {
        // single tables: the framework's aggregate pushdown
        if let Some(f) = orig::<P>().upper {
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
    let dp = Dp::<Dl<P>>::new(root, (*input_rel).relids, true);
    let tlist = if (*root).processed_tlist.is_null() { (*parse).targetList } else { (*root).processed_tlist };
    let mut group = Vec::new();
    // text grouped byte for byte: the column → what is selected for it
    let mut selected: HashMap<String, String> = HashMap::new();
    for sgc in items::<pg_sys::SortGroupClause>((*parse).groupClause) {
        let Some(tle) = items::<pg_sys::TargetEntry>(tlist).into_iter().find(|t| (**t).ressortgroupref == (*sgc).tleSortGroupRef)
        else {
            return;
        };
        let e = (*tle).expr as *mut pg_sys::Node;
        let t = pg_sys::exprType(e);
        // groups are equal values: what the source calls equal must be what PostgreSQL does
        let k = kind(t);
        if k == Kind::Other || !<Dl<P> as Dialect>::type_exact(t) || (k == Kind::Bool && !<Dl<P> as Dialect>::BOOL_VALUES) {
            return;
        }
        let Some(g) = dp.value(e) else { return };
        if k == Kind::Text {
            let Some((sel, items)) = <Dl<P> as Dialect>::text_group(&g) else { return };
            selected.insert(g, sel);
            group.extend(items);
        } else {
            group.push(g);
        }
    }
    // the output: grouping columns and aggregates only (a source like SQL Server cannot select a
    // comparison, and anything computed is left to PostgreSQL by not pushing)
    let mut cols = Vec::new();
    for e in items::<pg_sys::Node>((*(*output_rel).reltarget).exprs) {
        let e = strip(e);
        if !is_a(e, pg_sys::NodeTag::T_Var) && !is_a(e, pg_sys::NodeTag::T_Aggref) {
            return;
        }
        let Some(c) = dp.value(e) else { return };
        // a text column not grouped byte for byte (only in an aggregate's argument) is no output
        if is_a(e, pg_sys::NodeTag::T_Var) && kind(pg_sys::exprType(e)) == Kind::Text && !<Dl<P> as Dialect>::TEXT_EXACT && !selected.contains_key(&c) {
            return;
        }
        cols.push(selected.get(&c).cloned().unwrap_or(c));
    }
    let mut having = Vec::new();
    let hq = (*ex).havingQual;
    if !hq.is_null() {
        let parts = if is_a(hq, pg_sys::NodeTag::T_List) { items::<pg_sys::Node>(hq as _) } else { vec![hq] };
        for p in parts {
            let Some(h) = dp.cond(p) else { return };
            having.push(h);
        }
    }

    let mut sql = select_sql::<Dl<P>>(&cols, &(*j).from, &(*j).conds);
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
    add_paths::<Dl<P>>(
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
unsafe extern "C-unwind" fn get_plan<P: Pushdown>(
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
        return orig::<P>().plan.expect("GetForeignPlan")(root, rel, foreigntableid, best_path, tlist, scan_clauses, outer_plan);
    };
    // The base tables inside are not scanned on their own: free what planning left on them.
    for rti in &p.relids {
        let base = *(*root).simple_rel_array.add(*rti as usize);
        supabase_wrappers::release_rel_state::<OgError, P>(base);
    }
    // The scan's row is the target the remote SELECT was written from, kept with the path. Not the
    // path's target of now, nor rel->reltarget: PostgreSQL replaces both (with the final target, or
    // one whose computed columns wait for the LIMIT) — another number of columns, or the same
    // number of others, each value then in the wrong one. No column at all is a row too: `SELECT 1
    // FROM a JOIN b …`, or an EXISTS of them.
    let consts = 4 + p.relids.len() as i32;
    let row = if (*fdw_private).length > consts { pg_sys::list_nth(fdw_private, consts) as *mut pg_sys::List } else { ptr::null_mut() };
    if items::<pg_sys::Node>(row).len() != p.ncols {
        pgrx::error!("og_connectors: pushed-down scan lists {} columns, not {}", p.ncols, items::<pg_sys::Node>(row).len());
    }
    let private = pg_sys::list_truncate(pg_sys::list_copy(fdw_private), consts);
    pg_sys::make_foreignscan(tlist, ptr::null_mut(), 0, ptr::null_mut(), private, row, ptr::null_mut(), outer_plan)
}

// ------------------------------------------------------------------------------------------- execution
struct Scan<S> {
    src: S,
    sql: String,
    oids: Vec<pg_sys::Oid>,
    values: Vec<pg_sys::Datum>,
    nulls: Vec<bool>,
    row_ctx: pg_sys::MemoryContext,
}

unsafe fn ours(node: *mut pg_sys::ForeignScanState) -> bool {
    is_ours((*((*node).ss.ps.plan as *mut pg_sys::ForeignScan)).fdw_private)
}

fn fail(e: OgError) -> ! {
    pgrx::error!("og_connectors: {e}")
}

#[pg_guard]
unsafe extern "C-unwind" fn begin_scan<P: Pushdown>(node: *mut pg_sys::ForeignScanState, eflags: std::ffi::c_int) {
    let plan = (*node).ss.ps.plan as *mut pg_sys::ForeignScan;
    let Some(p) = read_private((*plan).fdw_private) else {
        return orig::<P>().begin.expect("BeginForeignScan")(node, eflags);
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
    let src = <P::S as Source>::connect(&server).unwrap_or_else(|e| fail(e));
    let desc = (*(*node).ss.ss_ScanTupleSlot).tts_tupleDescriptor;
    let natts = (*desc).natts as usize;
    let oids: Vec<pg_sys::Oid> = (*desc).attrs.as_slice(natts).iter().map(|a| a.atttypid).collect();
    let row_ctx = pg_sys::AllocSetContextCreateExtended(
        pg_sys::CurrentMemoryContext,
        c"og_connectors pushdown row".as_ptr(),
        pg_sys::ALLOCSET_DEFAULT_MINSIZE as usize,
        pg_sys::ALLOCSET_DEFAULT_INITSIZE as usize,
        pg_sys::ALLOCSET_DEFAULT_MAXSIZE as usize,
    );
    // Lives in the query's memory: freed with it, also when the query fails half-way.
    let scan = PgMemoryContexts::CurrentMemoryContext.leak_and_drop_on_delete(Scan {
        src,
        sql: p.sql,
        oids,
        values: vec![pg_sys::Datum::from(0usize); natts],
        nulls: vec![true; natts],
        row_ctx,
    });
    if eflags & pg_sys::EXEC_FLAG_EXPLAIN_ONLY as std::ffi::c_int == 0 {
        if let Err(e) = (*scan).src.run(&(*scan).sql, &(*scan).oids) {
            fail(e);
        }
    }
    (*node).fdw_state = scan as *mut c_void;
}

#[pg_guard]
unsafe extern "C-unwind" fn iterate_scan<P: Pushdown>(node: *mut pg_sys::ForeignScanState) -> *mut pg_sys::TupleTableSlot {
    if !ours(node) {
        return orig::<P>().iter.expect("IterateForeignScan")(node);
    }
    pgrx::check_for_interrupts!();
    let scan = &mut *((*node).fdw_state as *mut Scan<P::S>);
    let slot = (*node).ss.ss_ScanTupleSlot;
    if let Some(clear) = (*(*slot).tts_ops).clear {
        clear(slot);
    }
    let mut cells = match scan.src.next_row() {
        Err(e) => fail(e),
        Ok(None) => return slot,
        Ok(Some(c)) => c,
    };
    pg_sys::MemoryContextReset(scan.row_ctx);
    PgMemoryContexts::For(scan.row_ctx).switch_to(|_| {
        for n in 0..scan.oids.len() {
            match cells.get_mut(n).and_then(|c| c.take()).and_then(|c| c.into_datum()) {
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
unsafe extern "C-unwind" fn rescan_scan<P: Pushdown>(node: *mut pg_sys::ForeignScanState) {
    if !ours(node) {
        return orig::<P>().rescan.expect("ReScanForeignScan")(node);
    }
    let scan = &mut *((*node).fdw_state as *mut Scan<P::S>);
    scan.src.close();
    if let Err(e) = scan.src.run(&scan.sql, &scan.oids) {
        fail(e);
    }
}

#[pg_guard]
unsafe extern "C-unwind" fn end_scan<P: Pushdown>(node: *mut pg_sys::ForeignScanState) {
    if !ours(node) {
        return orig::<P>().end.expect("EndForeignScan")(node);
    }
    let state = (*node).fdw_state as *mut Scan<P::S>;
    if !state.is_null() {
        // stop the statement at the source if it still runs; the state goes with the query's memory
        (*state).src.close();
    }
}

#[pg_guard]
unsafe extern "C-unwind" fn explain_scan<P: Pushdown>(node: *mut pg_sys::ForeignScanState, es: *mut pg_sys::ExplainState) {
    if !ours(node) {
        if let Some(f) = orig::<P>().explain {
            f(node, es);
        }
        return;
    }
    let state = (*node).fdw_state as *mut Scan<P::S>;
    if state.is_null() {
        return;
    }
    let sql = CString::new((*state).sql.as_str()).unwrap_or_default();
    pg_sys::ExplainPropertyText(c"Remote SQL".as_ptr(), sql.as_ptr(), es);
}
