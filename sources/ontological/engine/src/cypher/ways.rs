//! Which relationships a pattern can cross when some of them are virtual.
//!
//! A stored relationship is read from the adjacency of its nodes, whatever its
//! type and direction. A virtual one is a join on the keys of its two node types,
//! so a hop is one join only when the query says which relationship it is, and
//! which way it runs. `(a:Office)-[r]-(x)` says neither: over virtual nodes it is
//! as many joins as there are relationships that can end in an Office — and read
//! from adjacency, where no virtual node is, it was no rows and no error.
//!
//! So a part of a query (the clauses up to a `WITH` or the `RETURN`) whose hops
//! can be crossed in several ways is compiled once for each combination of them,
//! every hop then being one relationship in one direction and every node it ends
//! in labelled, and the answers are put together (`UNION ALL`):
//!
//! ```text
//! MATCH (e:Equip {id: 1})-[:AT]->(a:Office)-[:UPPER]-(b:Office) RETURN count(b) AS n
//!
//! SELECT sum(x) FROM (          -- the part's own SELECT, over what each way gave
//!     SELECT count(*) AS x FROM equip JOIN office a JOIN office b ON a.upper_id = b.id …
//!     UNION ALL
//!     SELECT count(*) AS x FROM equip JOIN office a JOIN office b ON b.upper_id = a.id …)
//! ```
//!
//! Each of them is a statement a source can be sent whole. A union in place of the
//! one hop is not: the joins around it were made here, over every row of the
//! relationship (10 s for the query above against 1 s, and no answer in 40 s with
//! two more hops).
//!
//! The ways of a hop exclude each other, so no row is found twice: they differ in
//! the relationship's type or in its direction, and a node's relationship to
//! itself is left to one of the two directions ([`Way::Back`]). A virtual
//! relationship that is any of several joins is a way for each, which leaves out
//! what the ones before it find ([`RelPat::via`]).
//!
//! An `OPTIONAL MATCH` with several ways is each of them as a `MATCH`, and the
//! rows none of them matches (`NOT EXISTS`), its variables null.

use super::*;
use std::collections::{BTreeMap, HashSet};

/// The most combinations compiled. Each is a statement of its own.
const MOST: usize = 64;
/// The same for a pattern of one hop.
const MOST_OF_ONE: usize = 2000;

/// What is known of a node.
#[derive(Clone, Copy, PartialEq, Debug)]
enum Is {
    /// Nothing: it has no label, and no hop so far told.
    Open,
    /// It is of this type, or one under it.
    Type(i32),
    /// It is stored here.
    Stored,
    /// It is a value — `WITH`, `UNWIND`, `CALL` — whose node is looked up by its
    /// id among those stored here. Its type, if the part before knew it.
    Carried(Option<i32>),
}

type Known = BTreeMap<String, Is>;
/// The `MATCH` clauses of an `EXISTS { … }`.
type Block = Vec<(Vec<Pattern>, Option<Expr>)>;

/// What variables stand for where a pattern was written out otherwise: a list of
/// relationships is its hops, the far end of no hops at all is the near one.
type Means = BTreeMap<String, Expr>;

/// One combination: the clauses with every hop decided.
#[derive(Clone, Default)]
struct Arm {
    clauses: Vec<Clause>,
    known: Known,
    /// Variables of an `OPTIONAL MATCH` that found nothing.
    nulls: HashSet<String>,
    means: Means,
}

impl Arm {
    /// `e` as this arm reads it.
    fn read(&self, e: &Expr) -> Expr {
        without(&replaced(e, &self.means), &self.nulls)
    }
}

/// One way patterns can match together.
#[derive(Clone, Default)]
struct Found {
    patterns: Vec<Pattern>,
    known: Known,
    /// What the rest of the query says of variables, those not bound yet too.
    hints: std::rc::Rc<Known>,
    means: Means,
    /// What else holds of it.
    conds: Vec<Expr>,
}

impl Found {
    /// The condition of its clause, as it reads here.
    fn condition(&self, where_: Option<&Expr>) -> Option<Expr> {
        let parts: Vec<Expr> = where_.map(|w| replaced(w, &self.means)).into_iter().chain(self.conds.iter().cloned()).collect();
        (!parts.is_empty()).then(|| joined(BinOp::And, parts))
    }
}

/// A pattern matched as far as its node `at`.
#[derive(Clone)]
struct Partial {
    found: Found,
    sofar: Pattern,
    at: Is,
}

/// How what is matched beside the rows goes together with them.
#[derive(Clone, Copy, PartialEq)]
enum Beside {
    /// Each row with what was matched for it, or nulls.
    Optional,
    /// The rows something was matched for.
    With,
    /// The others.
    Without,
}

/// How one hop is crossed.
struct Step {
    rel: RelPat,
    /// The types its ends have to be of; `None` for a stored relationship.
    ends: Option<(i32, i32)>,
}

/// Why a query cannot be compiled this way, or that it need not be.
enum Stop {
    TooMany,
    Error(String),
}

impl From<String> for Stop {
    fn from(e: String) -> Self {
        Stop::Error(e)
    }
}

impl Compiler {
    /// Compile `body` — and leave its rows bound, for the projection returned —
    /// when it has to be compiled another way than as it stands. `None`: it does
    /// not, and nothing was done.
    pub(super) fn compile_ways(&mut self, body: &[Clause], proj: &Projection) -> CResult<Option<Projection>> {
        let virtuals = self.virtuals();
        let a_choice = |c: &Clause| matches!(c, Clause::Match { patterns, .. }
            if patterns.iter().flat_map(|p| &p.elems).filter_map(node).any(|n| !n.any.is_empty()));
        if !body.iter().any(|c| matches!(c, Clause::Match { .. }))
            || (virtuals.rels.is_empty() && (virtuals.nodes.is_empty() || !body.iter().any(a_choice)))
        {
            return Ok(None);
        }
        // Read whole, once: what follows asks about types over and over.
        self.graph_types();
        match self.compile_arms(body, proj) {
            Ok(done) => Ok(done),
            Err(Stop::Error(e)) => Err(e),
            Err(Stop::TooMany) => {
                let vars = self.part_vars(body);
                let items = Projection { items: star_items(&proj.items, &vars), ..proj.clone() };
                match self.in_steps(body) {
                    Ok(()) => Ok(Some(items)),
                    Err(Stop::Error(e)) => Err(e),
                    Err(Stop::TooMany) => Err(format!(
                        "a pattern here can be crossed in more than {MOST} ways and is one value, a path or a \
                         condition inside another: name its relationship types, label its nodes, or give it directions"
                    )),
                }
            }
        }
    }

    /// `body` as one statement for each combination of ways, [`MOST`] at most.
    fn compile_arms(&mut self, body: &[Clause], proj: &Projection) -> Result<Option<Projection>, Stop> {
        // One `EXISTS` for each way it can be there is what a source can be sent;
        // where that makes too many, one condition with all of them.
        let arms = match self.arms(body, true) {
            Err(Stop::TooMany) => self.arms(body, false)?,
            arms => arms?,
        };
        let vars = self.part_vars(body);
        let items = Projection { items: star_items(&proj.items, &vars), ..proj.clone() };
        if arms.len() == 1 {
            let arm = &arms[0];
            let own = self.in_arm(&items, arm)?;
            if same(&arm.clauses, body) && same(&own, &items) {
                return Ok(None);
            }
            arm.clauses.iter().try_for_each(|c| self.compile_read_clause(c))?;
            return Ok(Some(own));
        }
        if arms.is_empty() {
            // No relationship can join these nodes: no row, whatever is asked of it.
            let nothing = Arm { nulls: vars.iter().cloned().collect(), ..Default::default() };
            let never = Some(Expr::Lit(Lit::Bool(false)));
            self.compile_read_clause(&Clause::Match { patterns: Vec::new(), optional: false, where_: never })?;
            return Ok(Some(self.in_arm(&items, &nothing)?));
        }
        self.notes.push(format!("matched in {} ways, one statement each: virtual relationships of several types or directions", arms.len()));

        let split = Split::of(&items, &vars, &elements(body));
        let start = self.mark();
        let shared = match (&start.horizon, start.from.as_slice()) {
            // What a WITH handed on is computed once, not once per way.
            (Some((sql, read_as)), [_]) if start.horizon_cte.is_none() => Some((self.fresh("s"), sql.clone(), read_as.clone())),
            _ => None,
        };
        let mut sqls = Vec::new();
        let mut all: Option<Crossed> = None;
        for arm in &arms {
            self.back_to(&start);
            if let Some((name, _, read_as)) = &shared {
                self.from = vec![format!("{name} AS {read_as}")];
                self.horizon_cte = Some(name.clone());
            }
            arm.clauses.iter().try_for_each(|c| self.compile_read_clause(c))?;
            let mut inner = self.in_arm(&split.inner, arm)?;
            if split.once && inner.items.iter().all(|i| self.fixed(&i.expr)) {
                (inner.distinct, inner.limit) = (false, Some(Expr::Lit(Lit::Int(1))));
            }
            let nulls: Vec<bool> = inner.items.iter().map(|i| matches!(i.expr, Expr::Lit(Lit::Null))).collect();
            let (sql, crossed) = self.crossing(&inner)?;
            sqls.push(format!("({sql})"));
            all = Some(match all {
                None => crossed.with_nulls(&nulls),
                Some(a) => a.and(crossed.with_nulls(&nulls)),
            });
        }
        self.back_to(&start);
        self.wheres.clear();
        let with = shared.map(|(name, sql, _)| format!("WITH {name} AS MATERIALIZED ({sql})\n")).unwrap_or_default();
        self.cross(format!("{with}{}", sqls.join("\nUNION ALL\n")), all.unwrap_or_default().settled());
        Ok(Some(split.outer))
    }

    // ----------------------------------------------------------------------
    // Too many ways for one statement each
    // ----------------------------------------------------------------------

    /// `body` a piece at a time, the rows of each handed on to the next as a `WITH`
    /// would: the ways of the pieces add up where those of the whole multiply.
    /// Leaves the rows bound.
    fn in_steps(&mut self, body: &[Clause]) -> Result<(), Stop> {
        self.notes.push(format!("matched in steps: all at once it is more than {MOST} ways"));
        for c in body {
            match c {
                Clause::Match { patterns, optional, where_ } => self.step(patterns, *optional, where_.as_ref())?,
                c => self.handed_on(c)?,
            }
        }
        Ok(())
    }

    /// One clause, everything bound so far and by it still bound after it.
    fn handed_on(&mut self, c: &Clause) -> Result<(), Stop> {
        let c = std::slice::from_ref(c);
        let all = all_of(&self.part_vars(c));
        match self.compile_arms(c, &all)? {
            Some(proj) => self.compile_with(&proj, None)?,
            None => self.compile_read_clause(&c[0])?,
        }
        Ok(())
    }

    fn step(&mut self, patterns: &[Pattern], optional: bool, where_: Option<&Expr>) -> Result<(), Stop> {
        let whole = Clause::Match { patterns: patterns.to_vec(), optional, where_: where_.cloned() };
        match self.handed_on(&whole) {
            Err(Stop::TooMany) => {}
            done => return done,
        }
        // A path is one value of the whole pattern.
        if patterns.iter().any(|p| p.path_var.is_some()) {
            return Err(Stop::TooMany);
        }
        if optional {
            return self.beside(|slf| slf.step(patterns, false, where_), Beside::Optional);
        }
        let hops = self.single_hops(patterns);
        // What asks for a pattern itself comes last, on its own.
        let (last, mut conds): (Vec<Expr>, Vec<Expr>) = conjuncts(where_).into_iter().partition(has_pattern);
        let mut crossed: Vec<(String, bool)> = Vec::new();
        let mut at = 0;
        while at < hops.len() {
            let mut best = None;
            for end in at + 1..=hops.len() {
                let piece = &hops[at..end];
                let have: HashSet<String> = self.binds.keys().cloned().chain(piece.iter().flat_map(pattern_vars)).collect();
                let all: HashSet<String> = hops.iter().flat_map(pattern_vars).collect();
                let ready = |e: &Expr| {
                    let mut names = Vec::new();
                    names_in(e, &mut names);
                    names.iter().all(|n| have.contains(n) || !all.contains(n))
                };
                let (now, later): (Vec<Expr>, Vec<Expr>) = conds.iter().cloned().partition(ready);
                let own = rels_of(piece);
                let apart = own.iter().flat_map(|r| crossed.iter().map(move |c| apart(r, c)));
                let w: Vec<Expr> = now.into_iter().chain(apart).collect();
                let w = (!w.is_empty()).then(|| joined(BinOp::And, w));
                let c = Clause::Match { patterns: piece.to_vec(), optional: false, where_: w.clone() };
                match self.arms(std::slice::from_ref(&c), false) {
                    Ok(_) => best = Some((end, c, later, own)),
                    Err(Stop::TooMany) if end == at + 1 && own.iter().any(|(_, list)| *list) => {
                        // One walk is too many: a hop at a time.
                        self.walk_on(&piece[0], w.as_ref())?;
                        (at, conds) = (end, later);
                        crossed.extend(own);
                        best = None;
                        break;
                    }
                    Err(Stop::TooMany) if end == at + 1 => return Err(Stop::TooMany),
                    Err(Stop::TooMany) => break,
                    Err(e) => return Err(e),
                }
            }
            if let Some((end, c, later, own)) = best {
                self.handed_on(&c)?;
                (at, conds) = (end, later);
                crossed.extend(own);
            }
        }
        for w in conds.into_iter().chain(last) {
            let c = Clause::Match { patterns: Vec::new(), optional: false, where_: Some(w.clone()) };
            match (self.handed_on(&c), &w) {
                (Err(Stop::TooMany), Expr::Not(x)) if asks_for(x).is_some() => self.asked(asks_for(x), Beside::Without)?,
                (Err(Stop::TooMany), x) => self.asked(asks_for(x), Beside::With)?,
                (done, _) => done?,
            }
        }
        Ok(())
    }

    /// The rows for which the patterns of an `EXISTS` match, or do not.
    fn asked(&mut self, block: Option<Block>, how: Beside) -> Result<(), Stop> {
        let block = block.ok_or(Stop::TooMany)?;
        self.beside(|slf| block.iter().try_for_each(|(ps, w)| slf.step(ps, false, w.as_ref())), how)
    }

    /// Match more beside the rows so far, and put the two together by `how`: the
    /// rows are numbered, and what was matched says for which of them.
    fn beside(&mut self, matching: impl FnOnce(&mut Self) -> Result<(), Stop>, how: Beside) -> Result<(), Stop> {
        let row = hidden("row", &self.fresh(""));
        let (name, rows, read_as) = self.numbered(&row)?;
        let before = self.mark();
        matching(self)?;
        let vars = match how {
            Beside::Optional => self.part_vars(&[]),
            _ => vec![row.clone()],
        };
        let (matched, crossed) = self.crossing(&all_of(&vars))?;
        let had: Vec<String> = before.binds.keys().cloned().collect();
        self.back_to(&before);
        let (w, _) = read_as.split_once('(').unwrap_or((&read_as, ""));
        let m = self.fresh("m");
        let cols = |of: &[String]| of.iter().map(|c| quote_ident(c)).collect::<Vec<_>>().join(", ");
        let with = format!("WITH {name} AS MATERIALIZED ({rows}),\n{m} AS MATERIALIZED ({matched})\n");
        let found = format!("EXISTS (SELECT 1 FROM {m} AS _m({}) WHERE _m.{r} = {w}.{r})", cols(&crossed.cols), r = quote_ident(&row));
        if how != Beside::Optional {
            let not = if how == Beside::Without { "NOT " } else { "" };
            let mut vars = had;
            vars.sort();
            // The columns are what they were.
            let (_, same) = self.crossing(&all_of(&vars))?;
            let kept = vars.iter().map(|v| format!("{w}.{}", quote_ident(v))).collect::<Vec<_>>().join(", ");
            self.back_to(&before);
            self.cross(format!("{with}SELECT {kept} FROM {name} AS {read_as} WHERE {not}{found}"), same);
            return Ok(());
        }
        let nulls: Vec<bool> = crossed.cols.iter().map(|c| !had.contains(c)).collect();
        let kept: Vec<String> = crossed
            .cols
            .iter()
            .zip(&nulls)
            .map(|(c, null)| if *null { "NULL::jsonb".into() } else { format!("{w}.{}", quote_ident(c)) })
            .collect();
        let sql = format!(
            "{with}SELECT * FROM {m}\nUNION ALL\nSELECT {} FROM {name} AS {read_as} WHERE NOT {found}",
            kept.join(", ")
        );
        self.cross(sql, crossed);
        Ok(())
    }

    /// The rows so far with a number each in the column `row`, as a common table
    /// expression the caller writes: its name, its SQL, the alias it is read as.
    fn numbered(&mut self, row: &str) -> CResult<(String, String, String)> {
        let vars = self.part_vars(&[]);
        let mut all = all_of(&vars);
        if vars.is_empty() {
            all.items.push(ReturnItem { expr: Expr::Lit(Lit::Int(1)), alias: Some(hidden("one", "")), text: None });
        }
        let (sql, mut crossed) = self.crossing(&all)?;
        crossed.cols.push(row.into());
        crossed.carried.push(None);
        crossed.nodes.push(false);
        crossed.tids.push(None);
        self.cross(format!("SELECT _q.*, to_jsonb(row_number() OVER ()) AS _n FROM ({sql}) _q"), crossed);
        self.staged()
    }

    /// The horizon just crossed as a common table expression the caller writes.
    fn staged(&mut self) -> CResult<(String, String, String)> {
        let (name, read_as) = self.horizon_as_cte().ok_or("no rows to go on from")?;
        let (_, sql) = self.ctes.pop().ok_or("no rows to go on from")?;
        Ok((name, sql, read_as))
    }

    /// One walk `(x)-[r*min..max]-(y)`, a hop at a time: each step starts from the
    /// nodes the one before reached, and every length is a statement over those.
    fn walk_on(&mut self, p: &Pattern, where_: Option<&Expr>) -> Result<(), Stop> {
        let [PatElem::Node(x), PatElem::Rel(rel), PatElem::Node(y)] = p.elems.as_slice() else { return Err(Stop::TooMany) };
        let (min, upper) = rel.range.unwrap_or((1, Some(1)));
        let max = upper.unwrap_or_else(|| {
            self.walk_cut.set(Some(self.max_var_length.max(min)));
            self.max_var_length.max(min)
        });
        let name = |v: &Option<String>| v.clone().unwrap_or_default();
        let r = name(&rel.var);
        let mut stages: Vec<(String, String)> = Vec::new();
        let base = self.part_vars(&[]);
        if !base.is_empty() {
            let (sql, crossed) = self.crossing(&all_of(&base))?;
            self.cross(sql, crossed);
            let (name, sql, _) = self.staged()?;
            stages.push((name, sql));
        }
        let mut shown = base.clone();
        shown.extend([name(&x.var), name(&y.var)]);
        shown.sort();
        shown.dedup();
        let hop = |d: u32| hidden(&r, &d.to_string());
        let end = |d: u32| hidden(&r, &format!("to{d}"));
        let bare = |v: String| NodePat { var: Some(v), labels: Vec::new(), any: Vec::new(), props: Vec::new() };
        let mut outs: Vec<(String, Crossed)> = Vec::new();
        // One length: the rows, `y` and the list of hops with them.
        let out = |slf: &mut Self, d: u32, outs: &mut Vec<(String, Crossed)>, is: Option<&str>| -> Result<(), Stop> {
            let mut items = all_of(&shown);
            if let Some(is) = is {
                items.items.iter_mut().filter(|i| i.alias.as_ref() == y.var.as_ref()).for_each(|i| i.expr = Expr::Var(is.into()));
            }
            let list = Expr::List((1..=d).map(|i| Expr::Var(hop(i))).collect());
            items.items.push(ReturnItem { expr: list, alias: Some(r.clone()), text: None });
            outs.push(slf.crossing(&items)?);
            Ok(())
        };
        if min == 0 {
            let before = self.mark();
            let (a, b) = (name(&x.var), name(&y.var));
            let near = Pattern { path_var: None, elems: vec![PatElem::Node(x.clone())] };
            let far = Pattern { path_var: None, elems: vec![PatElem::Node(NodePat { var: Some(a.clone()), ..y.clone() })] };
            let id = |v: &str| Box::new(Expr::Func { name: "id".into(), args: vec![Expr::Var(v.into())], distinct: false });
            let bound = base.contains(&b) && a != b;
            let w = bound.then(|| Expr::Binary(BinOp::Eq, id(&a), id(&b)));
            self.step(&[near, far], false, w.as_ref())?;
            out(self, 0, &mut outs, (!bound).then_some(a.as_str()))?;
            self.back_to(&before);
        }
        let mut from = x.clone();
        for d in 1..=max {
            let one = RelPat { range: None, var: Some(hop(d)), ..rel.clone() };
            let apart: Vec<Expr> = (1..d).map(|i| apart(&(hop(d), false), &(hop(i), false))).collect();
            let w = (!apart.is_empty()).then(|| joined(BinOp::And, apart));
            let to = |np: NodePat| Pattern { path_var: None, elems: vec![PatElem::Node(from.clone()), PatElem::Rel(one.clone()), PatElem::Node(np)] };
            if d >= min {
                let before = self.mark();
                self.step(&[to(y.clone())], false, w.as_ref())?;
                out(self, d, &mut outs, None)?;
                self.back_to(&before);
            }
            if d < max {
                self.step(&[to(bare(end(d)))], false, w.as_ref())?;
                let (sql, crossed) = self.crossing(&all_of(&self.part_vars(&[])))?;
                self.cross(sql, crossed);
                let (name, sql, _) = self.staged()?;
                stages.push((name, sql));
                from = bare(end(d));
            }
        }
        let all = outs.iter().map(|(sql, _)| format!("({sql})")).collect::<Vec<_>>().join("\nUNION ALL\n");
        let crossed = outs.into_iter().map(|(_, c)| c).reduce(Crossed::and).unwrap_or_default();
        let with = stages.iter().map(|(n, sql)| format!("{n} AS MATERIALIZED ({sql})")).collect::<Vec<_>>();
        let with = if with.is_empty() { String::new() } else { format!("WITH {}\n", with.join(",\n")) };
        self.cross(format!("{with}{all}"), crossed.settled());
        if let Some(w) = where_ {
            self.handed_on(&Clause::Match { patterns: Vec::new(), optional: false, where_: Some(w.clone()) })?;
        }
        Ok(())
    }

    /// `patterns` a hop each, every node and relationship named.
    fn single_hops(&mut self, patterns: &[Pattern]) -> Vec<Pattern> {
        let mut out = Vec::new();
        for p in patterns {
            let mut elems = p.elems.clone();
            for e in &mut elems {
                let var = match e {
                    PatElem::Node(n) => &mut n.var,
                    PatElem::Rel(r) => &mut r.var,
                };
                if var.is_none() {
                    *var = Some(hidden("_", &self.fresh("")));
                }
            }
            let mut nodes = elems.iter();
            let Some(mut from) = nodes.next().cloned() else { continue };
            let mut alone = true;
            while let (Some(rel), Some(to)) = (nodes.next(), nodes.next()) {
                out.push(Pattern { path_var: None, elems: vec![from, rel.clone(), to.clone()] });
                // What it has to be was said where it was reached.
                from = PatElem::Node(NodePat {
                    var: node(to).and_then(|n| n.var.clone()),
                    labels: Vec::new(),
                    any: Vec::new(),
                    props: Vec::new(),
                });
                alone = false;
            }
            if alone {
                out.push(Pattern { path_var: None, elems: vec![from] });
            }
        }
        out
    }

    // ----------------------------------------------------------------------
    // The query, before anything is compiled
    // ----------------------------------------------------------------------

    /// `clauses` said more plainly: a relationship variable matched again is a
    /// relationship that is the same one, and — in a graph with virtual
    /// relationships — a `WITH` that only names variables is left out, so that a
    /// source is sent both sides of it at once.
    pub(super) fn plainer(&self, clauses: &[Clause]) -> Vec<Clause> {
        let mut out = matched_again(clauses);
        let virtuals = self.virtuals();
        if !virtuals.nodes.is_empty() {
            let is_virtual = |l: &String| {
                self.type_named(l).is_some_and(|t| self.subtypes_of(t).iter().any(|t| virtuals.nodes.contains_key(t)))
            };
            labels_of_where(&mut out, &is_virtual);
        }
        if !self.virtuals().rels.is_empty() {
            out = without_plain_withs(out);
        }
        out
    }

    /// The type called `name`, looked up once per compile.
    pub(super) fn type_named(&self, name: &str) -> Option<i32> {
        if let Some(t) = self.named.borrow().get(name) {
            return *t;
        }
        let t = types::try_type_id(self.gid, name);
        self.named.borrow_mut().insert(name.to_string(), t);
        t
    }

    fn name_of_type(&self, t: i32) -> Option<String> {
        self.graph_types().and_then(|g| g.names.get(&t).cloned()).or_else(|| types::try_type_name(t))
    }

    /// The variables bound before `body` or by it, in name order.
    fn part_vars(&self, body: &[Clause]) -> Vec<String> {
        let mut out: Vec<String> = self.binds.keys().cloned().collect();
        for c in body {
            match c {
                Clause::Match { patterns, .. } => patterns.iter().for_each(|p| out.extend(pattern_vars(p))),
                Clause::Unwind { alias, .. } => out.push(alias.clone()),
                Clause::Call { yields, .. } => out.extend(yields.iter().map(|(_, a)| a.clone())),
                _ => {}
            }
        }
        out.sort();
        out.dedup();
        out
    }

    /// `proj` as this arm reads it.
    fn in_arm(&self, proj: &Projection, arm: &Arm) -> CResult<Projection> {
        let mut own = proj.clone();
        for i in own.items.iter_mut().filter(|i| !matches!(i.expr, Expr::Star)) {
            // What it stands for here does not name it.
            i.alias = Some(i.name());
        }
        if arm.means.is_empty() && arm.nulls.is_empty() {
            own = proj.clone();
        }
        for e in own.items.iter_mut().map(|i| &mut i.expr).chain(own.order.iter_mut().map(|o| &mut o.expr)) {
            *e = match self.decided(&arm.read(e), &arm.known) {
                Ok(e) => e,
                Err(Stop::Error(e)) => return Err(e),
                Err(Stop::TooMany) => return Err(format!("a pattern here can be crossed in more than {MOST} ways: name its relationship types")),
            };
        }
        Ok(own)
    }

    /// Whether `e` has one value for all the rows of this arm.
    fn fixed(&self, e: &Expr) -> bool {
        match e {
            Expr::Lit(_) | Expr::Param(_) => true,
            Expr::List(xs) => xs.iter().all(|x| self.fixed(x)),
            Expr::Func { name, args, .. } => match (name.to_ascii_lowercase().as_str(), args.as_slice()) {
                ("type", [Expr::Var(v)]) => matches!(self.binds.get(v), Some(Bind::Scalar { sql })
                    if self.virtual_values.get(sql).is_some_and(|(_, held)| held.is_none())),
                ("labels", [Expr::Var(v)]) => {
                    matches!(self.binds.get(v), Some(Bind::Node { tid: Some(t), .. }) if self.subtypes_of(*t).len() == 1)
                }
                _ => false,
            },
            _ => false,
        }
    }

    // ----------------------------------------------------------------------
    // The combinations
    // ----------------------------------------------------------------------

    fn arms(&mut self, body: &[Clause], split_where: bool) -> Result<Vec<Arm>, Stop> {
        // The ways of one hop are what they are; it is several that multiply.
        self.most.set(if hops_in(body) > 1 { MOST } else { MOST_OF_ONE });
        let known = self
            .binds
            .iter()
            .map(|(v, b)| {
                let is = match b {
                    Bind::Node { tid: Some(t), .. } => Is::Type(*t),
                    Bind::Scalar { sql } => Is::Carried(self.carried_types.get(sql).copied()),
                    _ => Is::Carried(None),
                };
                (v.clone(), is)
            })
            .collect();
        let mut arms = vec![Arm { known, ..Default::default() }];
        // A label holds for its variable in every clause that has to match.
        let labels = self.labels_said(body)?;
        for clause in body {
            let mut next = Vec::new();
            for arm in &arms {
                next.extend(self.clause_ways(arm, clause, &labels, split_where)?);
                if next.len() > self.most.get() {
                    return Err(Stop::TooMany);
                }
            }
            arms = next;
        }
        for arm in &mut arms {
            self.write_labels(arm);
        }
        Ok(arms)
    }

    /// The types the labels in the clauses that must match give each variable.
    fn labels_said(&mut self, body: &[Clause]) -> CResult<Known> {
        let mut out = Known::new();
        for c in body {
            let Clause::Match { patterns, optional: false, .. } = c else { continue };
            for np in patterns.iter().flat_map(|p| &p.elems).filter_map(node) {
                let Some(v) = np.var.as_ref().filter(|_| !np.labels.is_empty()) else { continue };
                let is = self.said(np, out.get(v).copied().unwrap_or(Is::Open))?;
                out.insert(v.clone(), is);
            }
        }
        Ok(out)
    }

    /// What is known of a node pattern, with `before` known of its variable.
    fn said(&mut self, np: &NodePat, before: Is) -> CResult<Is> {
        if np.labels.is_empty() || matches!(before, Is::Carried(_)) {
            return Ok(before);
        }
        Ok(match (self.resolve_label_match(&np.labels)?, before) {
            // No such label, or no node with all of them: nothing virtual either.
            ((None, ..), _) => Is::Stored,
            ((Some(t), ..), Is::Type(u)) if self.is_subtype_of(u, t) => Is::Type(u),
            ((Some(t), ..), _) => Is::Type(t),
        })
    }

    /// Give a node the hops found the type of its label, also where the variable
    /// stands in another clause (`MATCH (n) MATCH (n)-[r]->(m)`).
    fn write_labels(&self, arm: &mut Arm) {
        for c in &mut arm.clauses {
            let Clause::Match { patterns, optional: false, .. } = c else { continue };
            for e in patterns.iter_mut().flat_map(|p| &mut p.elems) {
                let PatElem::Node(np) = e else { continue };
                if let Some(Is::Type(t)) = np.var.as_ref().and_then(|v| arm.known.get(v)) {
                    self.label(np, *t);
                }
            }
        }
    }

    fn label(&self, np: &mut NodePat, t: i32) {
        let name = self.name_of_type(t).filter(|n| !np.labels.contains(n));
        let said = np.labels.iter().filter_map(|l| self.type_named(l)).any(|l| self.is_subtype_of(l, t));
        if let Some(name) = name.filter(|_| !said) {
            np.labels.push(name);
        }
    }

    fn clause_ways(&mut self, arm: &Arm, clause: &Clause, labels: &Known, split_where: bool) -> Result<Vec<Arm>, Stop> {
        let with = |clause: Option<Clause>, known: Known, more: &[String], means: &Means| {
            let mut a = Arm { known, ..arm.clone() };
            a.clauses.extend(clause);
            a.nulls.extend(more.iter().cloned());
            a.means.extend(means.clone());
            a
        };
        let none = Means::new();
        let (patterns, optional, where_) = match clause {
            Clause::Match { patterns, optional, where_ } => (patterns, *optional, where_),
            Clause::Unwind { expr, alias } => {
                let expr = self.decided(&arm.read(expr), &arm.known)?;
                let mut known = arm.known.clone();
                known.insert(alias.clone(), Is::Carried(None));
                return Ok(vec![with(Some(Clause::Unwind { expr, alias: alias.clone() }), known, &[], &none)]);
            }
            Clause::Call { name, args, yields } => {
                let args = args.iter().map(|a| self.decided(&arm.read(a), &arm.known)).collect::<Result<_, _>>()?;
                let mut known = arm.known.clone();
                known.extend(yields.iter().map(|(_, v)| (v.clone(), Is::Carried(None))));
                return Ok(vec![with(Some(Clause::Call { name: name.clone(), args, yields: yields.clone() }), known, &[], &none)]);
            }
            other => return Ok(vec![with(Some(other.clone()), arm.known.clone(), &[], &none)]),
        };
        let where_ = where_.as_ref().map(|w| arm.read(w));
        let patterns: Vec<Pattern> =
            patterns.iter().map(|p| pattern_without(&pattern_replaced(p, &arm.means), &arm.nulls)).collect();
        let fresh: Vec<String> =
            patterns.iter().flat_map(pattern_vars).filter(|v| !arm.known.contains_key(v) && !arm.nulls.contains(v)).collect();
        // A pattern through a node that is not there matches nothing.
        let broken = patterns.iter().flat_map(pattern_vars).any(|v| arm.nulls.contains(&v));

        if !optional {
            if broken {
                return Ok(Vec::new());
            }
            let mut hints = labels.clone();
            let where_ = self.keys_of_ids(where_, &fresh, &mut hints);
            let mut out = Vec::new();
            for found in self.pattern_ways(&patterns, arm.known.clone(), hints, where_.as_ref())? {
                let Found { patterns, known, means, .. } = &found;
                let wheres = match found.condition(where_.as_ref()) {
                    Some(w) if !split_where => vec![Some(self.decided(&w, known)?)],
                    w => self.where_ways(w.as_ref(), known)?,
                };
                for w in wheres {
                    out.push(with(Some(Clause::Match { patterns: patterns.clone(), optional: false, where_: w }), known.clone(), &[], means));
                    if out.len() > self.most.get() {
                        return Err(Stop::TooMany);
                    }
                }
            }
            return Ok(out);
        }

        let ways = if broken { Vec::new() } else { self.pattern_ways(&patterns, closed(&arm.known), Known::new(), where_.as_ref())? };
        let inner = |slf: &mut Self, found: &Found| found.condition(where_.as_ref()).map(|w| slf.decided(&w, &found.known)).transpose();
        Ok(match ways.as_slice() {
            [] => vec![with(None, arm.known.clone(), &fresh, &none)],
            [found] if found.means.is_empty() => {
                let w = inner(self, found)?;
                // What it says of a node bound before is a condition of the match only.
                let mut after = arm.known.clone();
                after.extend(fresh.iter().filter_map(|v| Some((v.clone(), *found.known.get(v)?))));
                vec![with(Some(Clause::Match { patterns: found.patterns.clone(), optional: true, where_: w }), after, &[], &none)]
            }
            ways => {
                let mut out = Vec::new();
                let mut missed = Vec::new();
                for found in ways {
                    let w = inner(self, found)?;
                    let Found { patterns, known, means, .. } = found;
                    out.push(with(Some(Clause::Match { patterns: patterns.clone(), optional: false, where_: w.clone() }), known.clone(), &[], means));
                    missed.push(Expr::Not(Box::new(Expr::Exists(vec![(patterns.clone(), w)]))));
                }
                let missed = Some(joined(BinOp::And, missed));
                out.push(with(Some(Clause::Match { patterns: Vec::new(), optional: false, where_: missed }), arm.known.clone(), &fresh, &none));
                out
            }
        })
    }

    /// `id(n) = 123` of a virtual node says its type and, where the id is made of
    /// the key itself, its row: it is `n.key = 45`, which the source can be sent.
    /// (Left beside it, the id is computed here, and so is the join above.)
    fn keys_of_ids(&self, where_: Option<Expr>, fresh: &[String], known: &mut Known) -> Option<Expr> {
        let mut w = where_?;
        let virtuals = self.virtuals();
        for (v, ids) in pinned_ids(&w) {
            let Some(t) = ids.first().map(|i| crate::id::id_type(*i)).filter(|t| ids.iter().all(|i| crate::id::id_type(*i) == *t)) else {
                continue;
            };
            let Some(key) = virtuals.nodes.get(&t) else { continue };
            if !fresh.contains(&v) {
                continue;
            }
            let Some(is) = self.meet(known.get(&v).copied().unwrap_or(Is::Open), t) else { continue };
            known.insert(v.clone(), is);
            let of_keys = ids.iter().all(|i| crate::id::make_id(0, t, i & crate::id::LOCAL_MASK) == *i);
            if let (Some(key), true) = (key, of_keys && is == Is::Type(t)) {
                w = by_key(&w, &v, key);
            }
        }
        Some(w)
    }

    /// The conditions of a `MATCH`: more than one when it asks for a pattern that
    /// can be there in several ways. A source is sent an `EXISTS`, not an `OR` of
    /// them, so each way is asked for on its own, without the ones before it.
    fn where_ways(&mut self, where_: Option<&Expr>, known: &Known) -> Result<Vec<Option<Expr>>, Stop> {
        let Some(w) = where_ else { return Ok(vec![None]) };
        let mut parts = vec![w];
        let mut out: Vec<Option<Expr>> = vec![None];
        while let Some(e) = parts.pop() {
            if let Expr::Binary(BinOp::And, a, b) = e {
                parts.push(b);
                parts.push(a);
                continue;
            }
            let ways = match asks_for(e) {
                Some(block) => self.block_ways(&block, known)?,
                None => Vec::new(),
            };
            let alternatives = if ways.len() < 2 {
                vec![self.decided(e, known)?]
            } else {
                let tests: Vec<Expr> = ways.into_iter().map(Expr::Exists).collect();
                (0..tests.len())
                    .map(|i| {
                        tests[..i].iter().fold(tests[i].clone(), |e, before| {
                            Expr::Binary(BinOp::And, Box::new(e), Box::new(Expr::Not(Box::new(before.clone()))))
                        })
                    })
                    .collect()
            };
            out = out
                .iter()
                .flat_map(|o| {
                    alternatives.iter().map(move |a| {
                        Some(match o {
                            None => a.clone(),
                            Some(o) => Expr::Binary(BinOp::And, Box::new(o.clone()), Box::new(a.clone())),
                        })
                    })
                })
                .collect();
            if out.len() > self.most.get() {
                return Err(Stop::TooMany);
            }
        }
        Ok(out)
    }

    /// `e` with every pattern in it decided: an `OR` where it can be there in
    /// several ways, the lists of each put together where it is collected.
    fn decided(&self, e: &Expr, known: &Known) -> Result<Expr, Stop> {
        if let Expr::Not(x) = e {
            if let Some(block) = asks_for(x) {
                // Of none of them: each `NOT EXISTS` on its own is an anti-join.
                let ways = self.block_ways(&block, known)?;
                return Ok(match ways.len() {
                    0 => Expr::Lit(Lit::Bool(true)),
                    1 if same(&ways[0], &block) => e.clone(),
                    _ => joined(BinOp::And, ways.into_iter().map(|w| Expr::Not(Box::new(Expr::Exists(w))))),
                });
            }
        }
        if let Some(block) = asks_for(e) {
            let ways = self.block_ways(&block, known)?;
            return Ok(match ways.len() {
                0 => Expr::Lit(Lit::Bool(false)),
                1 if same(&ways[0], &block) => e.clone(),
                _ => joined(BinOp::Or, ways.into_iter().map(Expr::Exists)),
            });
        }
        if let Expr::PatternComp { pattern, filter, project } = e {
            let mut lists = Vec::new();
            for mut found in self.pattern_ways(&[(**pattern).clone()], closed(known), Known::new(), filter.as_deref())? {
                let own = |x: Option<Expr>| x.map(|x| self.decided(&x, &found.known).map(Box::new)).transpose();
                // What it lists where it does not say is its last node.
                let last = || {
                    let PatElem::Node(n) = pattern.elems.last()? else { return None };
                    n.var.clone().map(Expr::Var)
                };
                let shown = project.as_deref().cloned().or_else(last).map(|e| replaced(&e, &found.means));
                let (filter, project) = (own(found.condition(filter.as_deref()))?, own(shown)?);
                lists.push(Expr::PatternComp { pattern: Box::new(found.patterns.remove(0)), filter, project });
            }
            return Ok(if lists.is_empty() { Expr::List(Vec::new()) } else { joined(BinOp::Add, lists) });
        }
        e.map_children(&mut |x, _| self.decided(x, known))
    }

    /// The ways the `MATCH` clauses of an `EXISTS` can be there.
    fn block_ways(&self, block: &Block, known: &Known) -> Result<Vec<Block>, Stop> {
        let mut out: Vec<(Block, Known, Means)> = vec![(Vec::new(), closed(known), Means::new())];
        for (patterns, where_) in block {
            let mut next = Vec::new();
            for (done, known, means) in &out {
                let patterns: Vec<Pattern> = patterns.iter().map(|p| pattern_replaced(p, means)).collect();
                let where_ = where_.as_ref().map(|w| replaced(w, means));
                for found in self.pattern_ways(&patterns, known.clone(), Known::new(), where_.as_ref())? {
                    let w = found.condition(where_.as_ref()).map(|w| self.decided(&w, &found.known)).transpose()?;
                    let (mut done, mut means) = (done.clone(), means.clone());
                    done.push((found.patterns, w));
                    means.extend(found.means);
                    next.push((done, found.known, means));
                }
            }
            if next.len() > self.most.get() {
                return Err(Stop::TooMany);
            }
            out = next;
        }
        Ok(out.into_iter().map(|(b, ..)| b).collect())
    }

    /// The ways patterns that have to match together can be crossed.
    /// `known`: of the variables bound before; `hints`: of any.
    fn pattern_ways(&self, patterns: &[Pattern], known: Known, hints: Known, where_: Option<&Expr>) -> Result<Vec<Found>, Stop> {
        let pins = where_.map(pinned_ids).unwrap_or_default();
        let mut out = vec![Found { known, hints: hints.into(), ..Default::default() }];
        for p in patterns {
            let start = Pattern { path_var: p.path_var.clone(), elems: Vec::new() };
            let mut partial: Vec<Partial> =
                out.into_iter().map(|found| Partial { found, sofar: start.clone(), at: Is::Open }).collect();
            let mut hop: Option<&RelPat> = None;
            for e in &p.elems {
                let np = match e {
                    PatElem::Rel(r) => {
                        hop = Some(r);
                        continue;
                    }
                    PatElem::Node(np) => np,
                };
                let rel = hop.take();
                let mut next = Vec::new();
                for (np, apart) in self.choices(np) {
                    let before = next.len();
                    for st in &partial {
                        match rel {
                            None => next.extend(self.begun(st, &np)),
                            Some(rel) if rel.range.is_some() && (!self.can_be_stored(st.at) || self.walks_virtual(rel, st.at)?) => {
                                next.extend(self.walked(st, rel, &np, &pins)?)
                            }
                            Some(rel) => {
                                let mut rel = std::borrow::Cow::Borrowed(rel);
                                // No hop at all, from a node that may not be stored.
                                if let (Some((0, max)), Is::Carried(None)) = (rel.range, st.at) {
                                    next.extend(self.stayed(st, &np).map(|mut st| {
                                        if let Some(v) = &rel.var {
                                            st.found.means.insert(v.clone(), Expr::List(Vec::new()));
                                            st.found.known.insert(v.clone(), Is::Carried(None));
                                        }
                                        st
                                    }));
                                    if max == Some(0) {
                                        continue;
                                    }
                                    rel.to_mut().range = Some((1, max));
                                }
                                let rel = &*rel;
                                if let Some(to) = self.known_of(st, &np) {
                                    for s in self.steps(rel, st.at, to)? {
                                        next.extend(self.hopped(st, s, &np, &pins));
                                    }
                                }
                            }
                        }
                        if next.len() > self.most.get() {
                            return Err(Stop::TooMany);
                        }
                    }
                    if let Some(c) = apart {
                        next[before..].iter_mut().for_each(|st| st.found.conds.push(c.clone()));
                    }
                }
                partial = next;
            }
            out = partial
                .into_iter()
                .flat_map(|st| self.carried_alone(st))
                .map(|Partial { mut found, sofar, .. }| {
                    if !sofar.elems.is_empty() {
                        found.patterns.push(sofar);
                    }
                    found
                })
                .collect();
        }
        for found in out.iter_mut().filter(|f| !f.means.is_empty()) {
            found.patterns = found.patterns.iter().map(|p| pattern_replaced(p, &found.means)).collect();
        }
        Ok(out)
    }

    /// What is known of `np` where `st` goes on to it. `None`: nothing is what the
    /// query says of it.
    fn known_of(&self, st: &Partial, np: &NodePat) -> Option<Is> {
        let of = |known: &Known| np.var.as_ref().and_then(|v| known.get(v)).copied().filter(|is| *is != Is::Open);
        self.said_of(np, of(&st.found.known).or_else(|| of(&st.found.hints)).unwrap_or(Is::Open))
    }

    /// `(n:A|B)` one label at a time, no node under two of them. With each, what
    /// more has to be said to keep them apart.
    fn choices(&self, np: &NodePat) -> Vec<(NodePat, Option<Expr>)> {
        if np.any.is_empty() {
            return vec![(np.clone(), None)];
        }
        let mut sets: Vec<(&String, Vec<i32>)> =
            np.any.iter().map(|l| (l, self.type_named(l).map(|t| self.subtypes_of(t)).unwrap_or_default())).collect();
        sets.sort_by_key(|(_, ids)| std::cmp::Reverse(ids.len()));
        let mut out: Vec<(NodePat, Option<Expr>)> = Vec::new();
        let mut taken: Vec<(&String, Vec<i32>)> = Vec::new();
        for (l, ids) in sets {
            if (ids.is_empty() && !out.is_empty()) || (!ids.is_empty() && taken.iter().any(|(_, t)| ids.iter().all(|i| t.contains(i)))) {
                continue;
            }
            let mut np = NodePat { labels: vec![l.clone()], any: Vec::new(), ..np.clone() };
            let shared: Vec<Expr> = taken
                .iter()
                .filter(|(_, t)| ids.iter().any(|i| t.contains(i)))
                .map(|(o, _)| {
                    let v = np.var.get_or_insert_with(|| hidden("n", l)).clone();
                    Expr::Not(Box::new(Expr::HasLabel(Box::new(Expr::Var(v)), vec![(*o).clone()])))
                })
                .collect();
            out.push((np, (!shared.is_empty()).then(|| joined(BinOp::And, shared))));
            taken.push((l, ids));
        }
        out
    }

    /// `st` with the first node of its pattern.
    fn begun(&self, st: &Partial, np: &NodePat) -> Option<Partial> {
        let mut st = st.clone();
        st.at = self.known_of(&st, np)?;
        if let Some(v) = &np.var {
            st.found.known.insert(v.clone(), st.at);
        }
        st.sofar.elems.push(PatElem::Node(np.clone()));
        Some(st)
    }

    /// `MATCH (n)` of a value whose type is not known: that it is a node, which it
    /// says itself when a pattern of this query bound it. Else, and where it is a
    /// path, it is looked up: as a node stored here and as one of each virtual type.
    fn carried_alone(&self, mut st: Partial) -> Vec<Partial> {
        let [PatElem::Node(np)] = st.sofar.elems.as_slice() else { return vec![st] };
        let Some(v) = np.var.clone().filter(|_| matches!(st.at, Is::Carried(_)) && np.labels.is_empty()) else { return vec![st] };
        let var = || Box::new(Expr::Var(v.clone()));
        let read = matches!(self.binds.get(&v), Some(Bind::Scalar { sql }) if self.carried_nodes.contains(sql));
        if read && st.sofar.path_var.is_none() {
            let equal = |(k, x): &(String, Expr)| {
                Expr::Binary(BinOp::Eq, Box::new(Expr::Prop(var(), k.clone())), Box::new(x.clone()))
            };
            let props: Vec<Expr> = np.props.iter().map(equal).collect();
            st.found.conds.push(Expr::IsNull(var(), false));
            st.found.conds.extend(props);
            st.sofar.elems.clear();
            return vec![st];
        }
        let mut types: Vec<Option<i32>> = match st.at {
            Is::Carried(Some(t)) => vec![Some(t)],
            _ => std::iter::once(None).chain(self.virtuals().nodes.keys().copied().map(Some)).collect(),
        };
        types.sort_unstable();
        let as_type = |t: Option<i32>| {
            let mut st = st.clone();
            if let (Some(t), Some(PatElem::Node(np))) = (t, st.sofar.elems.first_mut()) {
                self.label(np, t);
                st.at = Is::Type(t);
                st.found.known.insert(v.clone(), st.at);
            }
            st
        };
        types.into_iter().map(as_type).collect()
    }

    /// `st` one hop further, to `np`. None: its nodes cannot be what the hop needs.
    fn hopped(&self, st: &Partial, step: Step, np: &NodePat, pins: &BTreeMap<String, Vec<i64>>) -> Option<Partial> {
        let (mut st, mut np) = (st.clone(), np.clone());
        let mut to = self.known_of(&st, &np)?;
        let stored = step.rel.way == Way::Stored;
        let meet = |is: Is, need: Option<i32>, np: &mut NodePat| -> Option<Is> {
            let Some(t) = need else {
                return (!stored || self.can_be_stored(is)).then_some(match is {
                    Is::Open if stored => Is::Stored,
                    is => is,
                });
            };
            let met = self.meet(is, t)?;
            let pinned = np.var.as_ref().and_then(|v| pins.get(v));
            if pinned.is_some_and(|ids| !ids.iter().any(|i| self.is_subtype_of(crate::id::id_type(*i), t))) {
                return None;
            }
            if let Is::Type(t) = met {
                self.label(np, t);
            }
            Some(met)
        };
        let Some(PatElem::Node(prev)) = st.sofar.elems.last_mut() else { return None };
        st.at = meet(st.at, step.ends.map(|e| e.0), prev)?;
        if let Some(v) = &prev.var {
            st.found.known.insert(v.clone(), st.at);
            if prev.var == np.var {
                to = st.at;
            }
        }
        st.at = meet(to, step.ends.map(|e| e.1), &mut np)?;
        if let Some(v) = &np.var {
            st.found.known.insert(v.clone(), st.at);
        }
        st.sofar.elems.push(PatElem::Rel(step.rel));
        st.sofar.elems.push(PatElem::Node(np));
        Some(st)
    }

    /// Whether a walk over `rel` from a node of which `from` is known can cross a
    /// virtual relationship.
    fn walks_virtual(&self, rel: &RelPat, from: Is) -> Result<bool, Stop> {
        if rel.way != Way::Any {
            return Ok(false);
        }
        let one = RelPat { range: None, ..rel.clone() };
        let mut seen = vec![from];
        let mut i = 0;
        while i < seen.len() {
            for s in self.steps(&one, seen[i], Is::Open)? {
                if s.ends.is_some() {
                    return Ok(true);
                }
                if s.rel.way == Way::Stored && !seen.contains(&Is::Stored) {
                    seen.push(Is::Stored);
                }
            }
            i += 1;
        }
        Ok(false)
    }

    /// The ways to walk `rel`, `*min..max`, to `np`: its hops written out, for
    /// each length. A hop between is a relationship and a node like any other.
    fn walked(&self, st: &Partial, rel: &RelPat, np: &NodePat, pins: &BTreeMap<String, Vec<i64>>) -> Result<Vec<Partial>, Stop> {
        let (min, upper) = rel.range.unwrap_or((1, Some(1)));
        let max = upper.unwrap_or_else(|| {
            // The cap of a walk that says no end: `og_cypher` says that there is one.
            self.walk_cut.set(Some(self.max_var_length.max(min)));
            self.max_var_length.max(min)
        });
        let hop_var = |d: u32| rel.var.as_ref().map(|v| hidden(v, &d.to_string()));
        let mean = |mut st: Partial, d: u32| {
            if let Some(v) = &rel.var {
                let hops = (1..=d).filter_map(|i| hop_var(i).map(Expr::Var)).collect();
                st.found.means.insert(v.clone(), Expr::List(hops));
                st.found.known.insert(v.clone(), Is::Carried(None));
            }
            st
        };
        let mut out: Vec<Partial> = Vec::new();
        if min == 0 {
            out.extend(self.stayed(st, np).map(|st| mean(st, 0)));
        }
        let between = NodePat { var: None, labels: Vec::new(), any: Vec::new(), props: Vec::new() };
        let mut reached = vec![st.clone()];
        for d in 1..=max {
            let one = RelPat { range: None, var: hop_var(d), ..rel.clone() };
            let mut on = Vec::new();
            for st in &reached {
                if let Some(to) = self.known_of(st, np).filter(|_| d >= min) {
                    for s in self.steps(&one, st.at, to)? {
                        out.extend(self.hopped(st, s, np, pins).map(|st| mean(st, d)));
                    }
                }
                if d < max {
                    for s in self.steps(&one, st.at, Is::Open)? {
                        on.extend(self.hopped(st, s, &between, pins));
                    }
                }
                if out.len() + on.len() > self.most.get() {
                    return Err(Stop::TooMany);
                }
            }
            reached = on;
        }
        Ok(out)
    }

    /// `st` after no hop at all: `np` is the node it is at.
    fn stayed(&self, st: &Partial, np: &NodePat) -> Option<Partial> {
        let mut st = st.clone();
        st.at = match (st.at, self.known_of(&st, np)?) {
            (at, Is::Type(t)) => self.meet(at, t)?,
            (Is::Open, is) => is,
            (at, Is::Stored) => self.can_be_stored(at).then_some(at)?,
            (at, _) => at,
        };
        let Some(PatElem::Node(prev)) = st.sofar.elems.last_mut() else { return None };
        for l in &np.labels {
            if !prev.labels.contains(l) {
                prev.labels.push(l.clone());
            }
        }
        prev.props.extend(np.props.iter().cloned());
        if let Some(b) = &np.var {
            match prev.var.clone() {
                None => prev.var = Some(b.clone()),
                Some(a) if a == *b => {}
                Some(a) if st.found.known.contains_key(b) => {
                    let id = |v: &str| Box::new(Expr::Func { name: "id".into(), args: vec![Expr::Var(v.into())], distinct: false });
                    st.found.conds.push(Expr::Binary(BinOp::Eq, id(&a), id(b)));
                }
                Some(a) => {
                    st.found.means.insert(b.clone(), Expr::Var(a));
                }
            }
            st.found.known.insert(b.clone(), st.at);
        }
        if let Is::Type(t) = st.at {
            self.label(prev, t);
        }
        if let Some(v) = &prev.var {
            st.found.known.insert(v.clone(), st.at);
        }
        Some(st)
    }

    /// [`Compiler::said`] for a pattern whose labels were resolved before.
    fn said_of(&self, np: &NodePat, before: Is) -> Option<Is> {
        let mut is = before;
        for l in &np.labels {
            let Some(t) = self.type_named(l) else { return Some(Is::Stored) };
            is = match is {
                // One stored here can have labels that are not each other's.
                Is::Type(_) | Is::Carried(Some(_)) => match self.meet(is, t) {
                    None if self.can_be_stored(is) && self.can_be_stored(Is::Type(t)) => is,
                    met => met?,
                },
                _ => Is::Type(t),
            };
        }
        Some(is)
    }

    /// The ways to cross `rel` from a node to a node.
    fn steps(&self, rel: &RelPat, from: Is, to: Is) -> Result<Vec<Step>, Stop> {
        let as_is = || vec![Step { rel: rel.clone(), ends: None }];
        if rel.way != Way::Any || rel.via.is_some() {
            return Ok(as_is());
        }
        let virtuals = self.virtuals();
        let wanted: Option<Vec<i32>> = match rel.types.is_empty() {
            true => None,
            false => {
                let named = rel.types.iter().filter_map(|t| self.type_named(t));
                Some(named.flat_map(|t| self.subtypes_of(t)).collect())
            }
        };
        let of: Vec<&crate::fabric::VirtualRel> =
            virtuals.rels.iter().filter(|v| wanted.as_ref().map_or(true, |w| w.contains(&v.rel_type))).collect();
        if of.is_empty() {
            return Ok(as_is());
        }
        // Walked where only stored ones can be.
        if rel.range.is_some() {
            return Ok(vec![Step { rel: RelPat { way: Way::Stored, ..rel.clone() }, ends: None }]);
        }
        // What `join_virtual_rel` refuses.
        if !rel.props.is_empty() && rel.types.len() == 1 && of[0].name == rel.types[0] {
            return Ok(as_is());
        }
        let mut out = Vec::new();
        // A virtual relationship has no properties to match.
        for v in of.iter().filter(|_| rel.props.is_empty()) {
            let fits = |a: i32, b: i32| self.meet(from, a).is_some() && self.meet(to, b).is_some();
            let there = matches!(rel.dir, Dir::Out | Dir::Both) && fits(v.src_type, v.dst_type);
            let back = matches!(rel.dir, Dir::In | Dir::Both) && fits(v.dst_type, v.src_type);
            // Both, and a node can be at both ends: once.
            let twice = there && back && (self.is_subtype_of(v.src_type, v.dst_type) || self.is_subtype_of(v.dst_type, v.src_type));
            // Any of several joins: each on its own, as no source joins two large
            // tables on an OR, and no two rows of them the same relationship.
            for via in (0..v.joins.len()).map(|k| (v.joins.len() > 1).then_some(k)) {
                let step = |dir: Dir, way: Way, ends| Step {
                    rel: RelPat { types: vec![v.name.clone()], dir, way, via, ..rel.clone() },
                    ends: Some(ends),
                };
                if there {
                    out.push(step(Dir::Out, Way::Any, (v.src_type, v.dst_type)));
                }
                if back {
                    out.push(step(Dir::In, if twice { Way::Back } else { Way::Any }, (v.dst_type, v.src_type)));
                }
            }
        }
        let stored = self.stored_rels(wanted.as_deref(), &virtuals);
        if stored && self.can_be_stored(from) && self.can_be_stored(to) {
            out.push(Step { rel: RelPat { way: Way::Stored, ..rel.clone() }, ends: None });
        }
        Ok(out)
    }

    /// A hop compiled on its own — a query that writes compiles its `MATCH` so —
    /// reads adjacency when it names no single relationship. From a virtual node
    /// that finds nothing, whatever there is: say so.
    pub(super) fn refuse_unseen(&self, from: &str, rel: &RelPat, to: &str) -> CResult<()> {
        if rel.way != Way::Any || self.virtuals().rels.is_empty() {
            return Ok(());
        }
        let virtuals = self.virtuals();
        let ends = [from, to].map(|a| self.alias_tid.get(a).copied().flatten());
        let Some(t) = ends.into_iter().flatten().find(|t| !self.can_be_stored(Is::Type(*t))) else { return Ok(()) };
        let named: Vec<i32> =
            rel.types.iter().filter_map(|t| self.type_named(t)).flat_map(|t| self.subtypes_of(t)).collect();
        if rel.types.is_empty() || virtuals.rels.iter().any(|v| named.contains(&v.rel_type)) {
            return Err(format!(
                "'{}' is virtual: here a relationship of its nodes has to be named, one type and both ends labelled",
                self.name_of_type(t).unwrap_or_default()
            ));
        }
        Ok(())
    }

    /// Whether the graph has relationships stored here of the types wanted.
    fn stored_rels(&self, wanted: Option<&[i32]>, virtuals: &crate::fabric::Virtuals) -> bool {
        self.stored_list()
            .iter()
            .any(|t| t.edge && wanted.map_or(true, |w| w.contains(&t.tid)) && !virtuals.rels.iter().any(|v| v.rel_type == t.tid))
    }

    /// Whether a node of which this is known can be one stored here.
    fn can_be_stored(&self, is: Is) -> bool {
        match is {
            Is::Type(t) | Is::Carried(Some(t)) => {
                let subs = self.subtypes_of(t);
                self.stored_list().iter().any(|s| !s.edge && subs.contains(&s.tid))
            }
            _ => true,
        }
    }

    fn stored_list(&self) -> std::rc::Rc<Vec<StoredNodeType>> {
        let epoch = self.epoch();
        Kept::get(&KEPT_STORED_TYPES, self.gid, epoch).unwrap_or_else(|| {
            let v = std::rc::Rc::new(query_stored_types("t.graph_id = $1", self.gid, true).into_iter().map(|(_, t)| t).collect::<Vec<_>>());
            Kept::keep(&KEPT_STORED_TYPES, self.gid, epoch, v.clone());
            v
        })
    }

    /// What is known of a node once it is also known to be of type `t`.
    fn meet(&self, is: Is, t: i32) -> Option<Is> {
        match is {
            Is::Open => Some(Is::Type(t)),
            Is::Type(u) if self.is_subtype_of(u, t) => Some(Is::Type(u)),
            Is::Type(u) if self.is_subtype_of(t, u) => Some(Is::Type(t)),
            Is::Stored if self.can_be_stored(Is::Type(t)) => Some(Is::Type(t)),
            Is::Carried(None) => Some(Is::Type(t)),
            Is::Carried(Some(u)) => self.meet(Is::Type(u), t),
            _ => None,
        }
    }

    // ----------------------------------------------------------------------
    // Starting over for each of them
    // ----------------------------------------------------------------------

    fn mark(&self) -> Mark {
        Mark {
            from: self.from.clone(),
            wheres: self.wheres.clone(),
            binds: self.binds.clone(),
            unwind_params: self.unwind_params.clone(),
            anchored_vars: self.anchored_vars.clone(),
            carried_lists: self.carried_lists.clone(),
            horizon: self.horizon.clone(),
            horizon_cte: self.horizon_cte.clone(),
            ctes: self.ctes.clone(),
            handed: self.handed.clone(),
        }
    }

    fn back_to(&mut self, m: &Mark) {
        self.from = m.from.clone();
        self.wheres = m.wheres.clone();
        self.binds = m.binds.clone();
        self.unwind_params = m.unwind_params.clone();
        self.anchored_vars = m.anchored_vars.clone();
        self.carried_lists = m.carried_lists.clone();
        self.horizon = m.horizon.clone();
        self.horizon_cte = m.horizon_cte.clone();
        self.ctes = m.ctes.clone();
        self.handed = m.handed.clone();
        self.hops = Hops::default();
    }
}

struct Mark {
    from: Vec<String>,
    wheres: Vec<String>,
    binds: HashMap<String, Bind>,
    unwind_params: HashMap<String, (String, String)>,
    anchored_vars: Vec<(String, Vec<Anchor>)>,
    carried_lists: HashMap<String, String>,
    horizon: Option<(String, String)>,
    horizon_cte: Option<String>,
    ctes: Vec<(String, String)>,
    handed: HashMap<String, (String, bool)>,
}

/// A null holds of every type.
const ANY: &str = "any";

impl Crossed {
    fn with_nulls(mut self, nulls: &[bool]) -> Self {
        for (i, _) in nulls.iter().enumerate().filter(|(_, n)| **n) {
            self.carried[i] = Some(ANY);
            self.nodes[i] = true;
            self.tids[i] = None;
        }
        self
    }

    /// What holds of the rows of both.
    fn and(mut self, other: Crossed) -> Self {
        let nulls: Vec<bool> = self.carried.iter().map(|c| *c == Some(ANY)).collect();
        for (a, b) in self.carried.iter_mut().zip(&other.carried) {
            *a = match (*a, *b) {
                (Some(ANY), x) | (x, Some(ANY)) => x,
                (x, y) if x == y => x,
                _ => None,
            };
        }
        self.nodes.iter_mut().zip(&other.nodes).for_each(|(a, b)| *a &= *b);
        for (i, (a, b)) in self.tids.iter_mut().zip(&other.tids).enumerate() {
            // A null is of no other type.
            *a = match (nulls.get(i), other.carried.get(i)) {
                (Some(true), _) => *b,
                (_, Some(Some(ANY))) => *a,
                _ => a.filter(|a| Some(*a) == *b),
            };
        }
        let more = |mine: &mut Vec<String>, other: Vec<String>| {
            for p in other {
                if !mine.contains(&p) {
                    mine.push(p);
                }
            }
        };
        more(&mut self.paths, other.paths);
        more(&mut self.path_lists, other.path_lists);
        self
    }

    fn settled(mut self) -> Self {
        self.carried.iter_mut().for_each(|c| if *c == Some(ANY) { *c = None });
        self
    }
}

// --------------------------------------------------------------------------
// A projection in two steps
// --------------------------------------------------------------------------

/// A projection over the rows of several statements: what each of them returns,
/// and the projection over that. `RETURN o.name AS n, count(e) AS c` is
/// `o.name, count(e)` in each and `n, sum(c)` over them; an aggregate that cannot
/// be made of parts takes its values from them instead.
#[derive(Debug)]
struct Split {
    inner: Projection,
    outer: Projection,
    /// Rows a statement returns more than once change nothing.
    once: bool,
}

struct Splitter<'a> {
    vars: &'a [String],
    elements: &'a Elements,
    /// Aggregates are computed in each statement and put together.
    parts: bool,
    leaves: Vec<(String, Expr)>,
}

/// Which variables are nodes and relationships, and whether they are there in
/// every row.
type Elements = HashMap<String, bool>;

impl Split {
    fn of(proj: &Projection, vars: &[String], elements: &Elements) -> Split {
        let order: Vec<OrderItem> = proj
            .order
            .iter()
            .map(|o| OrderItem {
                expr: match &o.expr {
                    e @ Expr::Var(v) if proj.items.iter().any(|i| i.name() == *v) => e.clone(),
                    e => proj.order_inlined(e).unwrap_or_else(|| e.clone()),
                },
                desc: o.desc,
            })
            .collect();
        let exprs = || proj.items.iter().map(|i| &i.expr).chain(order.iter().map(|o| &o.expr));
        let aggregated = exprs().any(|e| e.is_aggregate());
        let mut s = Splitter { vars, elements, parts: exprs().all(|e| in_parts(e, false)), leaves: Vec::new() };
        let items = proj
            .items
            .iter()
            .map(|i| ReturnItem { expr: s.outer(&i.expr, &mut Vec::new()), alias: Some(i.name()), text: None })
            .collect();
        let named = |e: &Expr| matches!(e, Expr::Var(v) if proj.items.iter().any(|i| i.name() == *v));
        let outer_order = order
            .iter()
            .map(|o| OrderItem { expr: if named(&o.expr) { o.expr.clone() } else { s.outer(&o.expr, &mut Vec::new()) }, desc: o.desc })
            .collect();
        let (parts, leaves) = (s.parts, s.leaves);
        let mut inner = Projection {
            items: leaves.into_iter().map(|(name, expr)| ReturnItem { expr, alias: Some(name), text: None }).collect(),
            // Rows that repeat change nothing: a source need not send them.
            distinct: (aggregated || proj.distinct) && !(aggregated && parts) && exprs().all(blind_expr),
            ..Default::default()
        };
        // The first rows of all are among the first rows of each.
        if !aggregated && !proj.distinct {
            inner.limit = match (&proj.skip, &proj.limit) {
                (None, Some(l @ (Expr::Lit(_) | Expr::Param(_)))) => Some(l.clone()),
                (Some(Expr::Lit(Lit::Int(s))), Some(Expr::Lit(Lit::Int(l)))) => s.checked_add(*l).map(|n| Expr::Lit(Lit::Int(n))),
                _ => None,
            };
            if inner.limit.is_some() {
                inner.order = order
                    .iter()
                    .map(|o| OrderItem { expr: proj.order_inlined(&o.expr).unwrap_or_else(|| o.expr.clone()), desc: o.desc })
                    .collect();
            }
        }
        let outer = Projection { items, order: outer_order, ..proj.clone() };
        let once = inner.distinct || (aggregated && parts);
        Split { inner, outer, once }
    }
}

impl Splitter<'_> {
    fn leaf(&mut self, e: Expr) -> Expr {
        let key = format!("{e:?}");
        let i = match self.leaves.iter().position(|(_, l)| format!("{l:?}") == key) {
            Some(i) => i,
            None => {
                self.leaves.push((format!("_x{}", self.leaves.len()), e));
                self.leaves.len() - 1
            }
        };
        Expr::Var(self.leaves[i].0.clone())
    }

    /// `e` over the columns the statements return.
    fn outer(&mut self, e: &Expr, locals: &mut Vec<String>) -> Expr {
        if let Expr::Func { name, args, distinct } = e {
            if e.is_aggregate_call() {
                let element = match args.as_slice() {
                    [Expr::Var(v)] => self.elements.get(v).map(|there| (v, *there)),
                    _ => None,
                };
                let count = name.eq_ignore_ascii_case("count");
                let call = |name: &str, args| Expr::Func { name: name.into(), args, distinct: *distinct };
                if self.parts {
                    let own = match element {
                        // Its rows are counted, not read.
                        Some((_, true)) if count => call("count", vec![Expr::Star]),
                        _ => e.clone(),
                    };
                    let part = self.leaf(own);
                    return call(if count { "sum" } else { name }, vec![part]);
                }
                if let (true, Some((v, _))) = (count, element) {
                    let id = self.leaf(Expr::Func { name: "id".into(), args: vec![Expr::Var(v.clone())], distinct: false });
                    return call(name, vec![id]);
                }
                return call(name, args.iter().map(|a| if matches!(a, Expr::Star) { a.clone() } else { self.outer(a, locals) }).collect());
            }
        }
        if !e.is_aggregate() {
            let mut names = Vec::new();
            names_in(e, &mut names);
            if !names.iter().any(|v| locals.contains(v)) {
                return if names.iter().any(|v| self.vars.contains(v)) || has_pattern(e) { self.leaf(e.clone()) } else { e.clone() };
            }
        }
        if let (Expr::MapProjection { var, items }, false) = (e, matches!(e, Expr::MapProjection { var, .. } if locals.contains(var))) {
            let Expr::Var(read_as) = self.leaf(Expr::Var(var.clone())) else { unreachable!() };
            let items = items
                .iter()
                .map(|it| match it {
                    MapProjItem::Entry(k, x) => MapProjItem::Entry(k.clone(), self.outer(x, locals)),
                    other => other.clone(),
                })
                .collect();
            return Expr::MapProjection { var: read_as, items };
        }
        e.map_children::<()>(&mut |x, var| {
            locals.extend(var.map(String::from));
            let out = self.outer(x, locals);
            if var.is_some() {
                locals.pop();
            }
            Ok(out)
        })
        .unwrap_or_else(|_| e.clone())
    }
}

/// Whether every aggregate in `e` can be made of the same aggregate over parts of
/// the rows. (`inside`: within a list comprehension, which has names of its own.)
fn in_parts(e: &Expr, inside: bool) -> bool {
    if !e.is_aggregate() {
        return true;
    }
    if let Expr::Func { name, args, distinct } = e {
        if e.is_aggregate_call() {
            return !distinct
                && !inside
                && matches!(name.to_ascii_lowercase().as_str(), "count" | "sum" | "min" | "max")
                && !args.iter().any(|a| a.is_aggregate());
        }
    }
    let mut ok = true;
    let _ = e.map_children::<()>(&mut |x, var| {
        ok &= in_parts(x, inside || var.is_some());
        Ok(x.clone())
    });
    ok
}

/// `RETURN *`: every variable, by name.
fn star_items(items: &[ReturnItem], vars: &[String]) -> Vec<ReturnItem> {
    items
        .iter()
        .flat_map(|i| match i.expr {
            Expr::Star => vars.iter().map(|v| ReturnItem { expr: Expr::Var(v.clone()), alias: Some(v.clone()), text: None }).collect(),
            _ => vec![i.clone()],
        })
        .collect()
}

/// The node and relationship variables of `body`: whether each is there in every
/// row (a `MATCH` bound it) or can be null.
fn elements(body: &[Clause]) -> Elements {
    let mut out = Elements::new();
    for c in body {
        let Clause::Match { patterns, optional, .. } = c else { continue };
        for e in patterns.iter().flat_map(|p| &p.elems) {
            let v = match e {
                PatElem::Node(n) => &n.var,
                // a list of relationships
                PatElem::Rel(r) if r.range.is_some() => continue,
                PatElem::Rel(r) => &r.var,
            };
            if let Some(v) = v {
                let there = out.entry(v.clone()).or_insert(!optional);
                *there |= !optional;
            }
        }
    }
    out
}

// --------------------------------------------------------------------------
// Reading and rewriting expressions
// --------------------------------------------------------------------------

fn same<T: std::fmt::Debug + ?Sized, U: std::fmt::Debug + ?Sized>(a: &T, b: &U) -> bool {
    format!("{a:?}") == format!("{b:?}")
}

fn node(e: &PatElem) -> Option<&NodePat> {
    match e {
        PatElem::Node(n) => Some(n),
        _ => None,
    }
}

fn pattern_vars(p: &Pattern) -> Vec<String> {
    let of = |e: &PatElem| match e {
        PatElem::Node(n) => n.var.clone(),
        PatElem::Rel(r) => r.var.clone(),
    };
    p.elems.iter().filter_map(of).chain(p.path_var.clone()).collect()
}

/// The hops of the patterns to match, a walk being more than one.
fn hops_in(body: &[Clause]) -> usize {
    let in_patterns = |ps: &[Pattern]| -> usize {
        ps.iter().flat_map(|p| &p.elems).map(|e| match e {
            PatElem::Rel(r) if r.range.is_some() => 2,
            PatElem::Rel(_) => 1,
            _ => 0,
        }).sum()
    };
    body.iter()
        .map(|c| match c {
            Clause::Match { patterns, where_, .. } => in_patterns(patterns) + where_.as_ref().map_or(0, |w| if has_pattern(w) { 2 } else { 0 }),
            _ => 0,
        })
        .sum()
}

/// Every one of `vars`, under its own name.
fn all_of(vars: &[String]) -> Projection {
    let item = |v: &String| ReturnItem { expr: Expr::Var(v.clone()), alias: Some(v.clone()), text: None };
    Projection { items: vars.iter().map(item).collect(), ..Default::default() }
}

/// The conditions `w` joins by AND.
fn conjuncts(w: Option<&Expr>) -> Vec<Expr> {
    let mut out = Vec::new();
    let mut parts: Vec<&Expr> = w.into_iter().collect();
    while let Some(e) = parts.pop() {
        match e {
            Expr::Binary(BinOp::And, a, b) => parts.extend([&**b, &**a]),
            e => out.push(e.clone()),
        }
    }
    out
}

/// That two hops of one `MATCH` are not the same relationship, each a
/// relationship or (`true`) a list of them.
fn apart(a: &(String, bool), b: &(String, bool)) -> Expr {
    let var = |v: &str| Box::new(Expr::Var(v.into()));
    match (a, b) {
        ((a, false), (b, false)) => Expr::Not(Box::new(Expr::Binary(BinOp::Eq, var(a), var(b)))),
        ((a, false), (b, true)) | ((b, true), (a, false)) => Expr::Not(Box::new(Expr::Binary(BinOp::In, var(a), var(b)))),
        ((a, true), (b, true)) => {
            let x = hidden("x", "");
            let filter = Box::new(Expr::Binary(BinOp::In, var(&x), var(b)));
            Expr::ListPred { kind: ListPredKind::None, var: x, source: var(a), filter }
        }
    }
}

/// The relationship variables of patterns that have names for all of them, and
/// whether each is a list.
fn rels_of(patterns: &[Pattern]) -> Vec<(String, bool)> {
    let of = |e: &PatElem| match e {
        PatElem::Rel(r) => Some((r.var.clone()?, r.range.is_some())),
        _ => None,
    };
    patterns.iter().flat_map(|p| &p.elems).filter_map(of).collect()
}

/// `MATCH ()-[r]->() MATCH ()-[r]->()`: the second `r` is the first — it was any
/// relationship, and `r` that one from there on.
fn matched_again(clauses: &[Clause]) -> Vec<Clause> {
    let mut bound: HashSet<String> = HashSet::new();
    let mut n = 0;
    let mut out = Vec::new();
    for c in clauses {
        out.push(match c {
            Clause::Match { patterns, optional, where_ } => {
                let (patterns, same) = named_again(patterns, &bound, &mut n);
                let where_ = where_.as_ref().map(|w| asked_again(w, &bound, &mut n));
                let conds: Vec<Expr> = where_.into_iter().chain(same).collect();
                bound.extend(rels_of(&patterns).into_iter().filter(|(v, list)| !list && !v.contains(HIDDEN)).map(|(v, _)| v));
                Clause::Match { patterns, optional: *optional, where_: (!conds.is_empty()).then(|| joined(BinOp::And, conds)) }
            }
            Clause::With { proj, .. } => {
                if !proj.items.iter().any(|i| matches!(i.expr, Expr::Star)) {
                    bound = proj.items.iter().filter(|i| matches!(&i.expr, Expr::Var(v) if bound.contains(v))).map(|i| i.name()).collect();
                }
                c.clone()
            }
            other => other.clone(),
        });
    }
    out
}

fn named_again(patterns: &[Pattern], bound: &HashSet<String>, n: &mut usize) -> (Vec<Pattern>, Vec<Expr>) {
    let mut patterns = patterns.to_vec();
    let mut same = Vec::new();
    for e in patterns.iter_mut().flat_map(|p| &mut p.elems) {
        let PatElem::Rel(RelPat { var: Some(v), range: None, .. }) = e else { continue };
        if bound.contains(v) {
            *n += 1;
            let own = hidden(v, &format!("again{n}"));
            same.push(Expr::Binary(BinOp::Eq, Box::new(Expr::Var(own.clone())), Box::new(Expr::Var(v.clone()))));
            *v = own;
        }
    }
    (patterns, same)
}

/// The same for the patterns a condition asks for.
fn asked_again(e: &Expr, bound: &HashSet<String>, n: &mut usize) -> Expr {
    if bound.is_empty() || !has_pattern(e) {
        return e.clone();
    }
    if let Some(block) = asks_for(e) {
        let mut any = false;
        let block: Block = block
            .iter()
            .map(|(ps, w)| {
                let (ps, same) = named_again(ps, bound, n);
                any |= !same.is_empty();
                let conds: Vec<Expr> = w.iter().map(|w| asked_again(w, bound, n)).chain(same).collect();
                (ps, (!conds.is_empty()).then(|| joined(BinOp::And, conds)))
            })
            .collect();
        return if any || matches!(e, Expr::Exists(_)) { Expr::Exists(block) } else { e.clone() };
    }
    e.map_children::<()>(&mut |x, _| Ok(asked_again(x, bound, n))).unwrap_or_else(|_| e.clone())
}

/// `MATCH (n) WHERE n:A` is `MATCH (n:A)`, and `n:A OR n:B` is `(n:A|B)`: said in
/// the pattern, they say which nodes to read — which a virtual type has to be
/// named for.
fn labels_of_where(clauses: &mut [Clause], is_virtual: &dyn Fn(&String) -> bool) {
    /// `n`, its labels, and whether one of them is enough.
    fn labels_in(e: &Expr) -> Option<(String, Vec<String>, bool)> {
        match e {
            Expr::HasLabel(n, ls) => match &**n {
                Expr::Var(v) => Some((v.clone(), ls.clone(), ls.len() == 1)),
                _ => None,
            },
            Expr::Binary(BinOp::Or, a, b) => {
                let ((v, mut ls, true), (w, more, true)) = (labels_in(a)?, labels_in(b)?) else { return None };
                ls.extend(more);
                (v == w).then_some((v, ls, true))
            }
            _ => None,
        }
    }
    let mut bound: HashSet<String> = HashSet::new();
    for c in clauses {
        match c {
            Clause::Match { patterns, where_, .. } => {
                let mut rest = Vec::new();
                for w in conjuncts(where_.as_ref()) {
                    let Some((v, ls, one)) = labels_in(&w).filter(|(v, ls, _)| !bound.contains(v) && ls.iter().any(is_virtual)) else {
                        rest.push(w);
                        continue;
                    };
                    let mut nodes: Vec<&mut NodePat> = patterns
                        .iter_mut()
                        .flat_map(|p| &mut p.elems)
                        .filter_map(|e| match e {
                            PatElem::Node(n) if n.var.as_ref() == Some(&v) => Some(n),
                            _ => None,
                        })
                        .collect();
                    if nodes.is_empty() || nodes.iter().any(|n| !n.labels.is_empty() || !n.any.is_empty()) {
                        rest.push(w);
                    } else if one && ls.len() > 1 {
                        nodes[0].any = ls;
                    } else {
                        nodes[0].labels = ls;
                    }
                }
                *where_ = (!rest.is_empty()).then(|| joined(BinOp::And, rest));
                bound.extend(patterns.iter().flat_map(pattern_vars));
            }
            Clause::Unwind { alias, .. } => {
                bound.insert(alias.clone());
            }
            Clause::Call { yields, .. } => bound.extend(yields.iter().map(|(_, a)| a.clone())),
            Clause::With { proj, .. } => bound.extend(proj.items.iter().map(|i| i.name())),
            _ => {}
        }
    }
}

/// `clauses` without each `WITH a, b` that hands on variables as they are, where
/// those it leaves behind are not named again.
fn without_plain_withs(clauses: Vec<Clause>) -> Vec<Clause> {
    let names_of = |c: &Clause| -> (HashSet<String>, bool) {
        let (mut names, mut star) = (Vec::new(), false);
        let mut projection = |p: &Projection, names: &mut Vec<String>| {
            for i in &p.items {
                star |= matches!(i.expr, Expr::Star);
                names_in(&i.expr, names);
            }
            p.order.iter().for_each(|o| names_in(&o.expr, names));
        };
        match c {
            Clause::Match { patterns, where_, .. } => {
                patterns.iter().for_each(|p| pattern_names(p, &mut names));
                where_.iter().for_each(|w| names_in(w, &mut names));
            }
            Clause::Unwind { expr, alias } => {
                names_in(expr, &mut names);
                names.push(alias.clone());
            }
            Clause::Call { args, yields, .. } => {
                args.iter().for_each(|a| names_in(a, &mut names));
                names.extend(yields.iter().map(|(_, a)| a.clone()));
            }
            Clause::With { proj, where_ } => {
                projection(proj, &mut names);
                where_.iter().for_each(|w| names_in(w, &mut names));
            }
            Clause::Return(proj) => projection(proj, &mut names),
            _ => {}
        }
        (names.into_iter().collect(), star)
    };
    let mut out: Vec<Clause> = Vec::new();
    let mut bound: HashSet<String> = HashSet::new();
    for (i, c) in clauses.iter().enumerate() {
        let Clause::With { proj, where_ } = c else {
            bound.extend(names_of(c).0);
            out.push(c.clone());
            continue;
        };
        let star = matches!(proj.items.as_slice(), [ReturnItem { expr: Expr::Star, .. }]);
        let plain = !proj.distinct
            && proj.order.is_empty()
            && proj.skip.is_none()
            && proj.limit.is_none()
            && (star || proj.items.iter().all(|i| matches!(&i.expr, Expr::Var(v) if *v == i.name())))
            && matches!(clauses.get(i + 1), Some(Clause::Match { .. }));
        let kept: HashSet<String> = if star { bound.clone() } else { proj.items.iter().map(|i| i.name()).collect() };
        // To the next WITH, which itself says what goes on.
        let rest = clauses[i + 1..].iter().scan(false, |over, c| {
            let last = std::mem::replace(over, *over || matches!(c, Clause::With { .. }));
            (!last).then(|| names_of(c))
        });
        let left: HashSet<&String> = bound.difference(&kept).collect();
        let named = left.is_empty() || !rest.into_iter().any(|(names, star)| star || left.iter().any(|v| names.contains(*v)));
        if plain && named && kept.is_subset(&bound) && !bound.is_empty() {
            if let Some(w) = where_ {
                out.push(Clause::Match { patterns: Vec::new(), optional: false, where_: Some(w.clone()) });
            }
        } else {
            out.push(c.clone());
            bound = kept;
        }
    }
    out
}

/// A name for what the query gave none, which no query can clash with by chance.
fn hidden(v: &str, more: &str) -> String {
    format!("{v}\u{b7}{more}")
}

/// `e` with what its variables stand for.
fn replaced(e: &Expr, means: &Means) -> Expr {
    if means.is_empty() {
        return e.clone();
    }
    match e {
        Expr::Var(v) if means.contains_key(v) => return means[v].clone(),
        Expr::PatternPred(p) => return Expr::PatternPred(Box::new(pattern_replaced(p, means))),
        _ => {}
    }
    let out = e
        .map_children::<()>(&mut |x, var| {
            // A name bound inside is another one.
            let inside: Means = means.iter().filter(|(v, _)| Some(v.as_str()) != var).map(|(v, x)| (v.clone(), x.clone())).collect();
            Ok(replaced(x, &inside))
        })
        .unwrap_or_else(|_| e.clone());
    match out {
        Expr::MapProjection { var, items } => match means.get(&var) {
            Some(Expr::Var(a)) => Expr::MapProjection { var: a.clone(), items },
            _ => Expr::MapProjection { var, items },
        },
        Expr::PatternComp { pattern, filter, project } => {
            Expr::PatternComp { pattern: Box::new(pattern_replaced(&pattern, means)), filter, project }
        }
        Expr::Exists(blocks) => Expr::Exists(
            blocks.into_iter().map(|(ps, w)| (ps.iter().map(|p| pattern_replaced(p, means)).collect(), w)).collect(),
        ),
        other => other,
    }
}

fn pattern_replaced(p: &Pattern, means: &Means) -> Pattern {
    let mut p = p.clone();
    if means.is_empty() {
        return p;
    }
    for e in &mut p.elems {
        let props = match e {
            PatElem::Node(n) => {
                if let Some(Expr::Var(a)) = n.var.as_ref().and_then(|v| means.get(v)) {
                    n.var = Some(a.clone());
                }
                &mut n.props
            }
            PatElem::Rel(r) => &mut r.props,
        };
        props.iter_mut().for_each(|(_, x)| *x = replaced(x, means));
    }
    p
}

/// Outside the clause that bound it, a node nothing is known of is one read from
/// what is stored here.
fn closed(known: &Known) -> Known {
    known.iter().map(|(v, is)| (v.clone(), if *is == Is::Open { Is::Stored } else { *is })).collect()
}

/// The patterns `e` asks for, if that is what it is.
fn asks_for(e: &Expr) -> Option<Block> {
    match e {
        Expr::PatternPred(p) => Some(vec![(vec![(**p).clone()], None)]),
        Expr::Exists(b) => Some(b.clone()),
        Expr::Func { name, args, .. } if name.eq_ignore_ascii_case("exists") => match args.as_slice() {
            [x @ (Expr::PatternPred(_) | Expr::Exists(_))] => asks_for(x),
            _ => None,
        },
        _ => None,
    }
}

/// `parts` with `op` between them, no deeper than it has to be.
fn joined(op: BinOp, parts: impl IntoIterator<Item = Expr>) -> Expr {
    let mut parts: Vec<Expr> = parts.into_iter().collect();
    while parts.len() > 1 {
        let mut rest = parts.into_iter();
        let mut next = Vec::new();
        while let Some(a) = rest.next() {
            next.push(match rest.next() {
                Some(b) => Expr::Binary(op, Box::new(a), Box::new(b)),
                None => a,
            });
        }
        parts = next;
    }
    parts.pop().unwrap_or(Expr::Lit(Lit::Null))
}

/// `id(v) = 123` in the condition `w` as `v.key = 45`, the same row.
fn by_key(w: &Expr, v: &str, key: &str) -> Expr {
    let of_v = |e: &Expr| pinned_ids(e).contains_key(v);
    let prop = || Box::new(Expr::Prop(Box::new(Expr::Var(v.into())), key.into()));
    let lit = |i: &i64| Expr::Lit(Lit::Int(i & crate::id::LOCAL_MASK));
    match w {
        Expr::Binary(BinOp::And, a, b) => Expr::Binary(BinOp::And, Box::new(by_key(a, v, key)), Box::new(by_key(b, v, key))),
        e if of_v(e) => match pinned_ids(e).remove(v).unwrap_or_default().as_slice() {
            [i] => Expr::Binary(BinOp::Eq, prop(), Box::new(lit(i))),
            ids => Expr::Binary(BinOp::In, prop(), Box::new(Expr::List(ids.iter().map(lit).collect()))),
        },
        e => e.clone(),
    }
}

/// The nodes a `WHERE` picks by literal ids.
fn pinned_ids(w: &Expr) -> BTreeMap<String, Vec<i64>> {
    let id_var = |e: &Expr| match e {
        Expr::Func { name, args, .. } if matches!(name.to_ascii_lowercase().as_str(), "id" | "elementid") => match args.as_slice() {
            [Expr::Var(v)] => Some(v.clone()),
            _ => None,
        },
        _ => None,
    };
    let literal = |e: &Expr| match e {
        Expr::Lit(Lit::Int(n)) => Some(*n),
        Expr::Lit(Lit::Str(s)) => s.parse().ok(),
        _ => None,
    };
    let mut out = BTreeMap::new();
    let mut parts = vec![w];
    while let Some(e) = parts.pop() {
        let (v, ids) = match e {
            Expr::Binary(BinOp::And, a, b) => {
                parts.extend([&**a, &**b]);
                continue;
            }
            Expr::Binary(BinOp::Eq, a, b) => match (id_var(a), id_var(b)) {
                (Some(v), _) => (v, literal(b).map(|i| vec![i])),
                (_, Some(v)) => (v, literal(a).map(|i| vec![i])),
                _ => continue,
            },
            Expr::Binary(BinOp::In, a, b) => match (id_var(a), &**b) {
                (Some(v), Expr::List(xs)) => (v, xs.iter().map(literal).collect()),
                _ => continue,
            },
            _ => continue,
        };
        if let Some(ids) = ids {
            out.insert(v, ids);
        }
    }
    out
}

/// The names `e` reads, those a list comprehension binds inside it left out.
fn names_in(e: &Expr, out: &mut Vec<String>) {
    match e {
        Expr::Var(v) => out.push(v.clone()),
        Expr::MapProjection { var, .. } => out.push(var.clone()),
        Expr::PatternPred(p) | Expr::PatternComp { pattern: p, .. } => pattern_names(p, out),
        Expr::Exists(b) => b.iter().flat_map(|(ps, _)| ps).for_each(|p| pattern_names(p, out)),
        _ => {}
    }
    let _ = e.map_children::<()>(&mut |x, var| {
        let mut inside = Vec::new();
        names_in(x, &mut inside);
        out.extend(inside.into_iter().filter(|v| Some(v.as_str()) != var));
        Ok(x.clone())
    });
}

fn pattern_names(p: &Pattern, out: &mut Vec<String>) {
    out.extend(pattern_vars(p));
    for e in &p.elems {
        let props = match e {
            PatElem::Node(n) => &n.props,
            PatElem::Rel(r) => &r.props,
        };
        props.iter().for_each(|(_, x)| names_in(x, out));
    }
}

fn has_pattern(e: &Expr) -> bool {
    if matches!(e, Expr::PatternPred(_) | Expr::PatternComp { .. } | Expr::Exists(_)) {
        return true;
    }
    let mut found = false;
    let _ = e.map_children::<()>(&mut |x, _| {
        found |= has_pattern(x);
        Ok(x.clone())
    });
    found
}

/// `e` with the variables `nulls` null.
fn without(e: &Expr, nulls: &HashSet<String>) -> Expr {
    const NULL: Expr = Expr::Lit(Lit::Null);
    let null = |e: &Expr| matches!(e, Expr::Lit(Lit::Null));
    if nulls.is_empty() {
        return e.clone();
    }
    let through = |p: &Pattern| pattern_vars(p).iter().any(|v| nulls.contains(v));
    match e {
        Expr::Var(v) if nulls.contains(v) => return NULL,
        Expr::MapProjection { var, .. } if nulls.contains(var) => return NULL,
        // Nothing matches through a node that is not there.
        Expr::PatternPred(p) => {
            return if through(p) { Expr::Lit(Lit::Bool(false)) } else { Expr::PatternPred(Box::new(pattern_without(p, nulls))) }
        }
        Expr::Exists(b) if b.iter().flat_map(|(ps, _)| ps).any(through) => return Expr::Lit(Lit::Bool(false)),
        Expr::PatternComp { pattern, .. } if through(pattern) => return Expr::List(Vec::new()),
        _ => {}
    }
    let out = e
        .map_children::<()>(&mut |x, var| {
            // A name bound inside is another one.
            let inside: HashSet<String> = nulls.iter().filter(|v| Some(v.as_str()) != var).cloned().collect();
            Ok(without(x, &inside))
        })
        .unwrap_or_else(|_| e.clone());
    match &out {
        Expr::Prop(b, _) | Expr::HasLabel(b, _) | Expr::Neg(b) if null(b) => NULL,
        Expr::Binary(op, a, b) if !matches!(op, BinOp::And | BinOp::Or | BinOp::Xor) && (null(a) || null(b)) => NULL,
        Expr::ListComp { source, .. } | Expr::ListPred { source, .. } if null(source) => NULL,
        Expr::Func { name, args, .. } if args.first().is_some_and(null) => match name.to_ascii_lowercase().as_str() {
            // No row has a value: 0, still an aggregate.
            "count" | "sum" => Expr::Binary(
                BinOp::Mul,
                Box::new(Expr::Func { name: "count".into(), args: vec![Expr::Star], distinct: false }),
                Box::new(Expr::Lit(Lit::Int(0))),
            ),
            // These take a null and answer.
            "coalesce" | "exists" | "collect" | "avg" | "min" | "max" | "stdev" | "percentile" => out,
            _ => NULL,
        },
        _ => out,
    }
}

fn pattern_without(p: &Pattern, nulls: &HashSet<String>) -> Pattern {
    let mut p = p.clone();
    if !nulls.is_empty() {
        for e in &mut p.elems {
            let props = match e {
                PatElem::Node(n) => &mut n.props,
                PatElem::Rel(r) => &mut r.props,
            };
            props.iter_mut().for_each(|(_, x)| *x = without(x, nulls));
        }
    }
    p
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cypher::parser::parse;

    fn split(q: &str) -> (String, String) {
        let q = parse(q).unwrap();
        let (last, body) = q.clauses.split_last().unwrap();
        let Clause::Return(p) = last else { panic!() };
        let vars: Vec<String> = ["a", "b", "r"].map(String::from).to_vec();
        let s = Split::of(p, &vars, &elements(body));
        let show = |p: &Projection| {
            let items: Vec<String> = p.items.iter().map(|i| format!("{} AS {}", i.expr.default_alias(), i.name())).collect();
            format!("{}{}", if p.distinct { "DISTINCT " } else { "" }, items.join(", "))
        };
        (show(&s.inner), show(&s.outer))
    }

    #[test]
    fn an_aggregate_is_made_of_parts() {
        let (i, o) = split("MATCH (a)-[r]-(b) RETURN type(r) AS t, count(b) AS n, max(b.x) AS m");
        assert_eq!(i, "type(r) AS _x0, count(*) AS _x1, max(b.x) AS _x2");
        assert_eq!(o, "_x0 AS t, sum(_x1) AS n, max(_x2) AS m");
    }

    #[test]
    fn one_that_is_not_takes_its_values() {
        let (i, o) = split("MATCH (a)-[r]-(b) RETURN a.x AS x, avg(b.x) AS m, count(b) AS n");
        assert_eq!(i, "a.x AS _x0, b.x AS _x1, id(b) AS _x2");
        assert_eq!(o, "_x0 AS x, avg(_x1) AS m, count(_x2) AS n");
        let (i, o) = split("MATCH (a)-[r]-(b) RETURN count(DISTINCT b) AS n");
        assert_eq!((i.as_str(), o.as_str()), ("DISTINCT id(b) AS _x0", "count(_x0) AS n"));
    }

    #[test]
    fn an_optional_node_can_be_null() {
        let (i, _) = split("MATCH (a) OPTIONAL MATCH (a)-[r]-(b) RETURN count(b) AS n, count(a) AS m");
        assert_eq!(i, "count(b) AS _x0, count(*) AS _x1");
    }

    #[test]
    fn what_is_null_reads_as_null() {
        let nulls = HashSet::from(["b".to_string()]);
        let q = parse("MATCH (a) RETURN b.x AS x, labels(b) AS l, coalesce(b.x, a.x) AS c, [b IN [1] | b] AS k").unwrap();
        let Some(Clause::Return(p)) = q.clauses.last() else { panic!() };
        let got: Vec<String> = p.items.iter().map(|i| format!("{:?}", without(&i.expr, &nulls))).collect();
        assert_eq!(got[0], "Lit(Null)");
        assert_eq!(got[1], "Lit(Null)");
        assert!(got[2].contains("Lit(Null)") && got[2].contains("Prop(Var(\"a\")"), "{}", got[2]);
        assert!(got[3].contains("Var(\"b\")"), "{}", got[3]);
    }
}
