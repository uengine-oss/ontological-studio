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
//! itself is left to one of the two directions ([`Way::Back`]).
//!
//! An `OPTIONAL MATCH` with several ways is each of them as a `MATCH`, and the
//! rows none of them matches (`NOT EXISTS`), its variables null.

use super::*;
use std::collections::{BTreeMap, HashSet};

/// The most combinations compiled. Each is a statement of its own.
const MOST: usize = 64;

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

/// One combination: the clauses with every hop decided.
#[derive(Clone, Default)]
struct Arm {
    clauses: Vec<Clause>,
    known: Known,
    /// Variables of an `OPTIONAL MATCH` that found nothing.
    nulls: HashSet<String>,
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
        if self.virtuals().rels.is_empty() || !body.iter().any(|c| matches!(c, Clause::Match { .. })) {
            return Ok(None);
        }
        // Read whole, once: what follows asks about types over and over.
        self.graph_types();
        // One `EXISTS` for each way it can be there is what a source can be sent;
        // where that makes too many, one condition with all of them.
        let arms = match self.arms(body, true) {
            Err(Stop::TooMany) => self.arms(body, false),
            arms => arms,
        };
        let arms = match arms {
            Ok(arms) => arms,
            Err(Stop::Error(e)) => return Err(e),
            Err(Stop::TooMany) => {
                if !body.iter().any(names_no_relationship) {
                    // Hops without a direction only: read in place, by `join_either_way`.
                    return Ok(None);
                }
                return Err(format!(
                    "this pattern can be crossed in more than {MOST} ways: name the relationship types, \
                     label its nodes, or give it directions"
                ));
            }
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
            // No relationship can join these nodes.
            for c in body {
                self.compile_read_clause(&nowhere(c))?;
            }
            let mut own = items;
            for e in own.items.iter_mut().map(|i| &mut i.expr).chain(own.order.iter_mut().map(|o| &mut o.expr)) {
                *e = unread(e);
            }
            return Ok(Some(own));
        }
        self.notes.push(format!("matched in {} ways, one statement each: virtual relationships of several types or directions", arms.len()));

        let split = Split::of(&items, &vars, &elements(body));
        let start = self.mark();
        let shared = match (&start.horizon, start.from.as_slice()) {
            // What a WITH handed on is computed once, not once per way.
            (Some((sql, read_as)), [_]) => Some((self.fresh("s"), sql.clone(), read_as.clone())),
            _ => None,
        };
        let mut sqls = Vec::new();
        let mut all: Option<Crossed> = None;
        for arm in &arms {
            self.back_to(&start);
            if let Some((name, _, read_as)) = &shared {
                self.from = vec![format!("{name} AS {read_as}")];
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
        for e in own.items.iter_mut().map(|i| &mut i.expr).chain(own.order.iter_mut().map(|o| &mut o.expr)) {
            *e = match self.decided(&without(e, &arm.nulls), &arm.known) {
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
                    if self.virtual_values.get(sql).is_some_and(|(_, always)| *always)),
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
                if next.len() > MOST {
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
        let with = |clause: Option<Clause>, known: Known, more: &[String]| {
            let mut a = Arm { known, ..arm.clone() };
            a.clauses.extend(clause);
            a.nulls.extend(more.iter().cloned());
            a
        };
        let (patterns, optional, where_) = match clause {
            Clause::Match { patterns, optional, where_ } => (patterns, *optional, where_),
            Clause::Unwind { expr, alias } => {
                let expr = self.decided(&without(expr, &arm.nulls), &arm.known)?;
                let mut known = arm.known.clone();
                known.insert(alias.clone(), Is::Carried(None));
                return Ok(vec![with(Some(Clause::Unwind { expr, alias: alias.clone() }), known, &[])]);
            }
            Clause::Call { name, args, yields } => {
                let args = args.iter().map(|a| self.decided(&without(a, &arm.nulls), &arm.known)).collect::<Result<_, _>>()?;
                let mut known = arm.known.clone();
                known.extend(yields.iter().map(|(_, v)| (v.clone(), Is::Carried(None))));
                return Ok(vec![with(Some(Clause::Call { name: name.clone(), args, yields: yields.clone() }), known, &[])]);
            }
            other => return Ok(vec![with(Some(other.clone()), arm.known.clone(), &[])]),
        };
        let where_ = where_.as_ref().map(|w| without(w, &arm.nulls));
        let patterns: Vec<Pattern> = patterns.iter().map(|p| pattern_without(p, &arm.nulls)).collect();
        let fresh: Vec<String> =
            patterns.iter().flat_map(pattern_vars).filter(|v| !arm.known.contains_key(v) && !arm.nulls.contains(v)).collect();
        // A pattern through a node that is not there matches nothing.
        let broken = patterns.iter().flat_map(pattern_vars).any(|v| arm.nulls.contains(&v));

        if !optional {
            if broken {
                return Ok(Vec::new());
            }
            let mut known = arm.known.clone();
            for (v, is) in labels {
                known.entry(v.clone()).and_modify(|k| if *k == Is::Open { *k = *is }).or_insert(*is);
            }
            let where_ = self.keys_of_ids(where_, &fresh, &mut known);
            let mut out = Vec::new();
            for (patterns, known) in self.pattern_ways(&patterns, known, where_.as_ref())? {
                let wheres = match &where_ {
                    Some(w) if !split_where => vec![Some(self.decided(w, &known)?)],
                    w => self.where_ways(w.as_ref(), &known)?,
                };
                for w in wheres {
                    out.push(with(Some(Clause::Match { patterns: patterns.clone(), optional: false, where_: w }), known.clone(), &[]));
                    if out.len() > MOST {
                        return Err(Stop::TooMany);
                    }
                }
            }
            return Ok(out);
        }

        let ways = if broken { Vec::new() } else { self.pattern_ways(&patterns, closed(&arm.known), where_.as_ref())? };
        let inner = |slf: &mut Self, known: &Known| where_.as_ref().map(|w| slf.decided(w, known)).transpose();
        Ok(match ways.as_slice() {
            [] => vec![with(None, arm.known.clone(), &fresh)],
            [(patterns, known)] => {
                let w = inner(self, known)?;
                // What it says of a node bound before is a condition of the match only.
                let mut after = arm.known.clone();
                after.extend(fresh.iter().filter_map(|v| Some((v.clone(), *known.get(v)?))));
                vec![with(Some(Clause::Match { patterns: patterns.clone(), optional: true, where_: w }), after, &[])]
            }
            ways => {
                let mut out = Vec::new();
                let mut none: Option<Expr> = None;
                for (patterns, known) in ways {
                    let w = inner(self, known)?;
                    out.push(with(Some(Clause::Match { patterns: patterns.clone(), optional: false, where_: w.clone() }), known.clone(), &[]));
                    let miss = Expr::Not(Box::new(Expr::Exists(vec![(patterns.clone(), w)])));
                    none = Some(match none {
                        None => miss,
                        Some(n) => Expr::Binary(BinOp::And, Box::new(n), Box::new(miss)),
                    });
                }
                out.push(with(Some(Clause::Match { patterns: Vec::new(), optional: false, where_: none }), arm.known.clone(), &fresh));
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
            if out.len() > MOST {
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
            for (mut patterns, known) in self.pattern_ways(&[(**pattern).clone()], closed(known), filter.as_deref())? {
                let own = |x: &Option<Box<Expr>>| x.as_ref().map(|x| self.decided(x, &known).map(Box::new)).transpose();
                lists.push(Expr::PatternComp { pattern: Box::new(patterns.remove(0)), filter: own(filter)?, project: own(project)? });
            }
            return Ok(if lists.is_empty() { Expr::List(Vec::new()) } else { joined(BinOp::Add, lists) });
        }
        e.map_children(&mut |x, _| self.decided(x, known))
    }

    /// The ways the `MATCH` clauses of an `EXISTS` can be there.
    fn block_ways(&self, block: &Block, known: &Known) -> Result<Vec<Block>, Stop> {
        let mut out: Vec<(Block, Known)> = vec![(Vec::new(), closed(known))];
        for (patterns, where_) in block {
            let mut next = Vec::new();
            for (done, known) in &out {
                for (patterns, known) in self.pattern_ways(patterns, known.clone(), where_.as_ref())? {
                    let w = where_.as_ref().map(|w| self.decided(w, &known)).transpose()?;
                    let mut done = done.clone();
                    done.push((patterns, w));
                    next.push((done, known));
                }
            }
            if next.len() > MOST {
                return Err(Stop::TooMany);
            }
            out = next;
        }
        Ok(out.into_iter().map(|(b, _)| b).collect())
    }

    /// The ways patterns that have to match together can be crossed.
    fn pattern_ways(&self, patterns: &[Pattern], known: Known, where_: Option<&Expr>) -> Result<Vec<(Vec<Pattern>, Known)>, Stop> {
        let pins = where_.map(pinned_ids).unwrap_or_default();
        let mut out = vec![(Vec::new(), known)];
        for p in patterns {
            let mut partial: Vec<(Vec<Pattern>, Pattern, Known, Is)> = out
                .into_iter()
                .map(|(done, known)| (done, Pattern { path_var: p.path_var.clone(), elems: Vec::new() }, known, Is::Open))
                .collect();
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
                for (done, sofar, known, from) in &partial {
                    let before = np.var.as_ref().and_then(|v| known.get(v)).copied().unwrap_or(Is::Open);
                    let to = self.said_of(np, before);
                    let mut go = |step: Option<RelPat>, ends: Option<(i32, i32)>, stored: bool| {
                        let (mut sofar, mut known, mut from, mut np) = (sofar.clone(), known.clone(), *from, np.clone());
                        let mut to = to;
                        if step.is_some() {
                            let Some(PatElem::Node(prev)) = sofar.elems.last_mut() else { return };
                            let looped = prev.var.is_some() && prev.var == np.var;
                            let meet = |is: Is, need: Option<i32>, np: &mut NodePat, slf: &Self| -> Option<Is> {
                                let Some(t) = need else {
                                    return (!stored || slf.can_be_stored(is)).then_some(match is {
                                        Is::Open if stored => Is::Stored,
                                        is => is,
                                    });
                                };
                                let met = slf.meet(is, t)?;
                                let pinned = np.var.as_ref().and_then(|v| pins.get(v));
                                if pinned.is_some_and(|ids| !ids.iter().any(|i| slf.is_subtype_of(crate::id::id_type(*i), t))) {
                                    return None;
                                }
                                if let Is::Type(t) = met {
                                    slf.label(np, t);
                                }
                                Some(met)
                            };
                            let Some(a) = meet(from, ends.map(|e| e.0), prev, self) else { return };
                            from = a;
                            if let Some(v) = &prev.var {
                                known.insert(v.clone(), from);
                            }
                            if looped {
                                to = from;
                            }
                            let Some(b) = meet(to, ends.map(|e| e.1), &mut np, self) else { return };
                            to = b;
                        }
                        if let Some(v) = &np.var {
                            known.insert(v.clone(), to);
                        }
                        sofar.elems.extend(step.map(PatElem::Rel));
                        sofar.elems.push(PatElem::Node(np));
                        next.push((done.clone(), sofar, known, to));
                    };
                    match rel {
                        None => go(None, None, false),
                        Some(rel) => {
                            for s in self.steps(rel, *from, to)? {
                                let stored = s.rel.way == Way::Stored;
                                go(Some(s.rel), s.ends, stored);
                            }
                        }
                    }
                }
                if next.len() > MOST {
                    return Err(Stop::TooMany);
                }
                partial = next;
            }
            out = partial
                .into_iter()
                .map(|(mut done, p, known, _)| {
                    done.push(p);
                    (done, known)
                })
                .collect();
        }
        Ok(out)
    }

    /// [`Compiler::said`] for a pattern whose labels were resolved before.
    fn said_of(&self, np: &NodePat, before: Is) -> Is {
        if np.labels.is_empty() || matches!(before, Is::Carried(_)) {
            return before;
        }
        let mut is = before;
        for l in &np.labels {
            let Some(t) = self.type_named(l) else { return Is::Stored };
            is = match is {
                Is::Type(u) if self.is_subtype_of(u, t) => Is::Type(u),
                _ => Is::Type(t),
            };
        }
        is
    }

    /// The ways to cross `rel` from a node to a node.
    fn steps(&self, rel: &RelPat, from: Is, to: Is) -> Result<Vec<Step>, Stop> {
        let as_is = || vec![Step { rel: rel.clone(), ends: None }];
        if rel.way != Way::Any {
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
        let one = rel.types.len() == 1 && of[0].name == rel.types[0];
        let gone = [from, to].into_iter().find_map(|is| match is {
            Is::Type(t) | Is::Carried(Some(t)) if !self.can_be_stored(is) => self.name_of_type(t),
            _ => None,
        });
        if rel.range.is_some() || (one && !rel.props.is_empty()) {
            return match gone {
                // Named, `join_virtual_rel` says why; not named, it was no rows.
                Some(t) if !one => Err(Stop::Error(format!(
                    "a variable-length pattern walks relationships stored here, and '{t}' is virtual: \
                     write its hops out, one by one"
                ))),
                // It starts or ends where a virtual one could be crossed too:
                // what the stored ones reach is only part of the answer.
                None if !one => match of.iter().find(|v| {
                    let touches = |is: Is| matches!(is, Is::Type(_)) && (self.meet(is, v.src_type).is_some() || self.meet(is, v.dst_type).is_some());
                    touches(from) || touches(to)
                }) {
                    Some(v) => Err(Stop::Error(format!(
                        "a variable-length pattern walks relationships stored here, and '{}' is virtual: \
                         name the types to walk, or write the hops out, one by one",
                        v.name
                    ))),
                    None => Ok(as_is()),
                },
                _ => Ok(as_is()),
            };
        }
        if matches!(from, Is::Carried(_)) || matches!(to, Is::Carried(_)) {
            return match gone {
                Some(t) if !one => Err(Stop::Error(format!(
                    "a node of the virtual type '{t}' is only a value after WITH, UNWIND or CALL: \
                     match its relationships in the same part of the query"
                ))),
                _ => Ok(as_is()),
            };
        }
        let mut out = Vec::new();
        // A virtual relationship has no properties to match.
        for v in of.iter().filter(|_| rel.props.is_empty()) {
            let fits = |a: i32, b: i32| self.meet(from, a).is_some() && self.meet(to, b).is_some();
            let there = matches!(rel.dir, Dir::Out | Dir::Both) && fits(v.src_type, v.dst_type);
            let back = matches!(rel.dir, Dir::In | Dir::Both) && fits(v.dst_type, v.src_type);
            // Both, and a node can be at both ends: once.
            let twice = there && back && (self.is_subtype_of(v.src_type, v.dst_type) || self.is_subtype_of(v.dst_type, v.src_type));
            let step = |dir: Dir, way: Way, ends| Step {
                rel: RelPat { types: vec![v.name.clone()], dir, way, ..rel.clone() },
                ends: Some(ends),
            };
            if there {
                out.push(step(Dir::Out, Way::Any, (v.src_type, v.dst_type)));
            }
            if back {
                out.push(step(Dir::In, if twice { Way::Back } else { Way::Any }, (v.dst_type, v.src_type)));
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
        for (a, b) in self.carried.iter_mut().zip(&other.carried) {
            *a = match (*a, *b) {
                (Some(ANY), x) | (x, Some(ANY)) => x,
                (x, y) if x == y => x,
                _ => None,
            };
        }
        self.nodes.iter_mut().zip(&other.nodes).for_each(|(a, b)| *a &= *b);
        self.tids.iter_mut().zip(&other.tids).for_each(|(a, b)| if a != b { *a = None });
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

/// Whether a hop of this clause names no relationship type, or several.
fn names_no_relationship(c: &Clause) -> bool {
    let Clause::Match { patterns, .. } = c else { return false };
    patterns.iter().flat_map(|p| &p.elems).any(|e| matches!(e, PatElem::Rel(r) if r.types.len() != 1))
}

/// This clause where no relationship can be crossed: nothing is read for it.
fn nowhere(c: &Clause) -> Clause {
    match c {
        Clause::Match { patterns, optional, where_ } => {
            let never = Expr::Lit(Lit::Bool(false));
            let where_ = match where_ {
                None => never,
                Some(w) => Expr::Binary(BinOp::And, Box::new(never), Box::new(unread(w))),
            };
            Clause::Match { patterns: patterns.iter().map(unread_pattern).collect(), optional: *optional, where_: Some(where_) }
        }
        Clause::Unwind { expr, alias } => Clause::Unwind { expr: unread(expr), alias: alias.clone() },
        Clause::Call { name, args, yields } => {
            Clause::Call { name: name.clone(), args: args.iter().map(unread).collect(), yields: yields.clone() }
        }
        other => other.clone(),
    }
}

fn unread_pattern(p: &Pattern) -> Pattern {
    let mut p = p.clone();
    for e in &mut p.elems {
        if let PatElem::Rel(r) = e {
            r.way = Way::Stored;
        }
    }
    p
}

/// `e` where there is no row to compute it for: its patterns need not be decided.
fn unread(e: &Expr) -> Expr {
    let out = e.map_children::<()>(&mut |x, _| Ok(unread(x))).unwrap_or_else(|_| e.clone());
    match out {
        Expr::PatternPred(p) => Expr::PatternPred(Box::new(unread_pattern(&p))),
        Expr::PatternComp { pattern, filter, project } => {
            Expr::PatternComp { pattern: Box::new(unread_pattern(&pattern)), filter, project }
        }
        Expr::Exists(blocks) => {
            Expr::Exists(blocks.into_iter().map(|(ps, w)| (ps.iter().map(unread_pattern).collect(), w)).collect())
        }
        other => other,
    }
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

fn joined(op: BinOp, parts: impl IntoIterator<Item = Expr>) -> Expr {
    let mut parts = parts.into_iter();
    let first = parts.next().unwrap_or(Expr::Lit(Lit::Null));
    parts.fold(first, |a, b| Expr::Binary(op, Box::new(a), Box::new(b)))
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
            "coalesce" | "exists" | "collect" | "avg" | "stdev" | "percentile" => out,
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
