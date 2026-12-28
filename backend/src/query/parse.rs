use serde_json::Value;
use std::collections::HashMap;

#[derive(Debug, Clone)]
pub struct Query {
    pub clauses: Vec<Clause>,
    pub ret: ReturnClause,
}

#[derive(Debug, Clone)]
pub enum Clause {
    Unwind { list: ValueExpr, alias: String },
    Match {
        optional: bool,
        patterns: Vec<Pattern>,
        filter: Option<Expr>,
    },
    With {
        items: Vec<WithItem>,
        filter: Option<Expr>,
    },
}

#[derive(Debug, Clone)]
pub struct WithItem {
    pub item: ReturnItem,
    pub alias: Option<String>,
}

#[derive(Debug, Clone)]
pub struct Pattern {
    pub nodes: Vec<NodePat>,
    pub rels: Vec<RelPat>,
}

#[derive(Debug, Clone)]
pub struct NodePat {
    pub var: String,
    pub label: String,
    pub props: Vec<(String, ValueExpr)>,
}

#[derive(Debug, Clone)]
pub struct RelPat {
    pub var: Option<String>,
    pub rel_type: String,
    pub dir: RelDir,
    pub hops: Option<(u8, u8)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RelDir {
    Out,
    In,
    Undirected,
}

#[derive(Debug, Clone)]
pub enum Expr {
    Or(Box<Expr>, Box<Expr>),
    And(Box<Expr>, Box<Expr>),
    Not(Box<Expr>),
    Cmp {
        left: ValueExpr,
        op: CmpOp,
        right: ValueExpr,
    },
}

#[derive(Debug, Clone, Copy)]
pub enum CmpOp {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    In,
    Contains,
    StartsWith,
    EndsWith,
    IsNull,
    IsNotNull,
}

#[derive(Debug, Clone)]
pub enum ValueExpr {
    Prop { var: String, prop: String },
    Var(String),
    Param(String),
    Literal(Value),
    List(Vec<ValueExpr>),
}

#[derive(Debug, Clone)]
pub struct ReturnClause {
    pub distinct: bool,
    pub items: Vec<ReturnItem>,
    pub aliases: Vec<Option<String>>,
    pub order: Option<(ReturnItem, bool)>,
    pub skip: Option<i64>,
    pub limit: Option<i64>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum ReturnItem {
    Var(String),
    Prop { var: String, prop: String },
    Count { arg: CountArg },
    Agg { func: AggFn, arg: CountArg },
}

impl ReturnItem {
    pub fn is_aggregate(&self) -> bool {
        matches!(self, ReturnItem::Count { .. } | ReturnItem::Agg { .. })
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum AggFn {
    Min,
    Max,
    Sum,
    Avg,
    Collect,
    CountDistinct,
}

impl AggFn {
    pub fn name(self) -> &'static str {
        match self {
            AggFn::Min => "min",
            AggFn::Max => "max",
            AggFn::Sum => "sum",
            AggFn::Avg => "avg",
            AggFn::Collect => "collect",
            AggFn::CountDistinct => "count",
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum CountArg {
    Star,
    Var(String),
    Prop { var: String, prop: String },
}

#[derive(Debug, Clone)]
pub struct ParseError {
    pub code: &'static str,
    pub message: String,
}

pub fn parse_query(input: &str) -> Result<Query, ParseError> {
    let upper = strip_strings(input).to_ascii_uppercase();
    for word in ["CREATE", "MERGE", "SET", "DELETE", "REMOVE", "CALL", "UNION"] {
        if has_word(&upper, word) {
            return Err(err("write_rejected", format!("{word} is not allowed")));
        }
    }
    let mut p = Parser::new(input);
    let mut clauses = Vec::new();
    loop {
        if p.eat_kw("UNWIND") {
            let list = p.value()?;
            p.expect_kw("AS")?;
            let alias = p.ident()?;
            clauses.push(Clause::Unwind { list, alias });
        } else if p.eat_kw("OPTIONAL") {
            p.expect_kw("MATCH")?;
            clauses.push(p.match_clause(true)?);
        } else if p.eat_kw("MATCH") {
            clauses.push(p.match_clause(false)?);
        } else if p.eat_kw("WITH") {
            clauses.push(p.with_clause()?);
        } else {
            break;
        }
    }
    if clauses.is_empty() {
        return Err(err("unsupported_cypher", "expected MATCH"));
    }
    p.expect_kw("RETURN")?;
    let distinct = p.eat_kw("DISTINCT");
    let mut items = Vec::new();
    let mut aliases = Vec::new();
    loop {
        let WithItem { item, alias } = p.with_item()?;
        items.push(item);
        aliases.push(alias);
        if !p.eat(",") {
            break;
        }
    }
    let order = if p.eat_kw("ORDER") {
        p.expect_kw("BY")?;
        let item = p.return_item()?;
        let desc = if p.eat_kw("DESC") {
            true
        } else {
            p.eat_kw("ASC");
            false
        };
        Some((item, desc))
    } else {
        None
    };
    let skip = if p.eat_kw("SKIP") { Some(p.integer()?) } else { None };
    let limit = if p.eat_kw("LIMIT") { Some(p.integer()?) } else { None };
    p.eat(";");
    p.skip_ws();
    if p.pos < p.src.len() {
        return Err(err("unsupported_cypher", "unexpected trailing input"));
    }
    Ok(Query {
        clauses,
        ret: ReturnClause {
            distinct,
            items,
            aliases,
            order,
            skip,
            limit,
        },
    })
}

fn strip_strings(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    let mut quote = None;
    for c in input.chars() {
        match quote {
            Some(q) if c == q => quote = None,
            Some(_) => {}
            None if c == '\'' || c == '"' => {
                quote = Some(c);
                out.push(' ');
            }
            None => out.push(c),
        }
    }
    out
}

fn has_word(upper: &str, word: &str) -> bool {
    upper
        .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
        .any(|w| w == word)
}

fn err(code: &'static str, message: impl Into<String>) -> ParseError {
    ParseError {
        code,
        message: message.into(),
    }
}

struct Parser<'a> {
    src: &'a str,
    pos: usize,
    labels: HashMap<String, String>,
}

impl<'a> Parser<'a> {
    fn new(src: &'a str) -> Self {
        Self { src, pos: 0, labels: HashMap::new() }
    }

    fn skip_ws(&mut self) {
        while self.pos < self.src.len() && self.src.as_bytes()[self.pos].is_ascii_whitespace() {
            self.pos += 1;
        }
    }

    fn eat(&mut self, s: &str) -> bool {
        self.skip_ws();
        if self.src[self.pos..].starts_with(s) {
            self.pos += s.len();
            true
        } else {
            false
        }
    }

    fn eat_kw(&mut self, kw: &str) -> bool {
        self.skip_ws();
        let rest = &self.src[self.pos..];
        if rest.len() >= kw.len() && rest.as_bytes()[..kw.len()].eq_ignore_ascii_case(kw.as_bytes()) {
            let after = rest[kw.len()..].chars().next();
            if after.map(|c| c.is_ascii_alphanumeric() || c == '_').unwrap_or(false) {
                return false;
            }
            self.pos += kw.len();
            true
        } else {
            false
        }
    }

    fn expect_kw(&mut self, kw: &str) -> Result<(), ParseError> {
        if self.eat_kw(kw) {
            Ok(())
        } else {
            Err(err("unsupported_cypher", format!("expected {kw}")))
        }
    }

    fn ident(&mut self) -> Result<String, ParseError> {
        self.skip_ws();
        let start = self.pos;
        let bytes = self.src.as_bytes();
        if start >= bytes.len() || !(bytes[start].is_ascii_alphabetic() || bytes[start] == b'_') {
            return Err(err("unsupported_cypher", "expected identifier"));
        }
        self.pos += 1;
        while self.pos < bytes.len()
            && (bytes[self.pos].is_ascii_alphanumeric() || bytes[self.pos] == b'_')
        {
            self.pos += 1;
        }
        Ok(self.src[start..self.pos].to_string())
    }

    fn integer(&mut self) -> Result<i64, ParseError> {
        self.skip_ws();
        let start = self.pos;
        while self.pos < self.src.len() && self.src.as_bytes()[self.pos].is_ascii_digit() {
            self.pos += 1;
        }
        if start == self.pos {
            return Err(err("unsupported_cypher", "expected integer"));
        }
        self.src[start..self.pos]
            .parse()
            .map_err(|_| err("unsupported_cypher", "expected integer"))
    }

    fn match_clause(&mut self, optional: bool) -> Result<Clause, ParseError> {
        let mut patterns = vec![self.pattern()?];
        while self.eat(",") {
            patterns.push(self.pattern()?);
        }
        let filter = if self.eat_kw("WHERE") {
            Some(self.expr()?)
        } else {
            None
        };
        Ok(Clause::Match {
            optional,
            patterns,
            filter,
        })
    }

    fn with_clause(&mut self) -> Result<Clause, ParseError> {
        let mut items = vec![self.with_item()?];
        while self.eat(",") {
            items.push(self.with_item()?);
        }
        let filter = if self.eat_kw("WHERE") {
            Some(self.expr()?)
        } else {
            None
        };
        self.labels = items
            .iter()
            .filter_map(|i| match &i.item {
                ReturnItem::Var(v) => Some((i.alias.clone().unwrap_or_else(|| v.clone()), self.labels.get(v)?.clone())),
                _ => None,
            })
            .collect();
        Ok(Clause::With { items, filter })
    }

    fn with_item(&mut self) -> Result<WithItem, ParseError> {
        let item = self.return_item()?;
        let alias = if self.eat_kw("AS") {
            Some(self.ident()?)
        } else {
            None
        };
        Ok(WithItem { item, alias })
    }

    fn pattern(&mut self) -> Result<Pattern, ParseError> {
        let mut nodes = vec![self.node()?];
        let mut rels = Vec::new();
        loop {
            self.skip_ws();
            if self.src[self.pos..].starts_with("<-") {
                self.pos += 2;
                rels.push(self.rel(RelDir::In)?);
                if !self.eat("-") {
                    return Err(err("unsupported_cypher", "expected - after relationship"));
                }
                nodes.push(self.node()?);
            } else if self.src[self.pos..].starts_with('-') {
                self.pos += 1;
                let dir = if self.src[self.pos..].starts_with('[') {
                    RelDir::Undirected
                } else {
                    return Err(err("unsupported_cypher", "expected relationship"));
                };
                let mut rel = self.rel(dir)?;
                if self.eat("->") {
                    rel.dir = RelDir::Out;
                } else if self.eat("-") {
                    rel.dir = RelDir::Undirected;
                } else {
                    return Err(err("unsupported_cypher", "expected -> or -"));
                }
                rels.push(rel);
                nodes.push(self.node()?);
            } else {
                break;
            }
        }
        Ok(Pattern { nodes, rels })
    }

    fn node(&mut self) -> Result<NodePat, ParseError> {
        if !self.eat("(") {
            return Err(err("unsupported_cypher", "expected ("));
        }
        let var = self.ident()?;
        let label = if self.eat(":") {
            let label = self.ident()?;
            self.labels.insert(var.clone(), label.clone());
            label
        } else {
            self.labels.get(&var).cloned().ok_or_else(|| err("unguarded_raw_rejected", "node label required"))?
        };
        let mut props = Vec::new();
        if self.eat("{") {
            loop {
                let key = self.ident()?;
                if !self.eat(":") {
                    return Err(err("unsupported_cypher", "expected : in prop map"));
                }
                props.push((key, self.value()?));
                if self.eat("}") {
                    break;
                }
                if !self.eat(",") {
                    return Err(err("unsupported_cypher", "expected , or }"));
                }
            }
        }
        if !self.eat(")") {
            return Err(err("unsupported_cypher", "expected )"));
        }
        Ok(NodePat { var, label, props })
    }

    fn rel(&mut self, dir: RelDir) -> Result<RelPat, ParseError> {
        if !self.eat("[") {
            return Err(err("unguarded_raw_rejected", "relationship type required"));
        }
        let var = if self.src[self.pos..].starts_with(':') {
            None
        } else {
            Some(self.ident()?)
        };
        if !self.eat(":") {
            return Err(err("unguarded_raw_rejected", "relationship type required"));
        }
        let rel_type = self.ident()?;
        let hops = if self.eat("*") {
            Some(self.var_len()?)
        } else {
            None
        };
        if !self.eat("]") {
            return Err(err("unsupported_cypher", "expected ]"));
        }
        Ok(RelPat {
            var,
            rel_type,
            dir,
            hops,
        })
    }

    fn var_len(&mut self) -> Result<(u8, u8), ParseError> {
        self.skip_ws();
        let has_min = self
            .src
            .as_bytes()
            .get(self.pos)
            .map(|b| b.is_ascii_digit())
            .unwrap_or(false);
        let min = if has_min { self.integer()? } else { 1 };
        let max = if self.eat("..") {
            let has_max = self
                .src
                .as_bytes()
                .get(self.pos)
                .map(|b| b.is_ascii_digit())
                .unwrap_or(false);
            if has_max {
                self.integer()?
            } else {
                3
            }
        } else if has_min {
            min
        } else {
            3
        };
        if min < 1 || max < min || max > 3 {
            return Err(err("unsupported_cypher", "variable length max depth is 3"));
        }
        Ok((min as u8, max as u8))
    }

    fn expr(&mut self) -> Result<Expr, ParseError> {
        let mut left = self.and_expr()?;
        while self.eat_kw("OR") {
            let right = self.and_expr()?;
            left = Expr::Or(Box::new(left), Box::new(right));
        }
        Ok(left)
    }

    fn and_expr(&mut self) -> Result<Expr, ParseError> {
        let mut left = self.not_expr()?;
        while self.eat_kw("AND") {
            let right = self.not_expr()?;
            left = Expr::And(Box::new(left), Box::new(right));
        }
        Ok(left)
    }

    fn not_expr(&mut self) -> Result<Expr, ParseError> {
        if self.eat_kw("NOT") {
            Ok(Expr::Not(Box::new(self.cmp()?)))
        } else {
            self.cmp()
        }
    }

    fn cmp(&mut self) -> Result<Expr, ParseError> {
        if self.eat("(") {
            let inner = self.expr()?;
            if !self.eat(")") {
                return Err(err("unsupported_cypher", "expected )"));
            }
            return Ok(inner);
        }
        let left = self.value()?;
        self.skip_ws();
        if self.eat_kw("IS") {
            let op = if self.eat_kw("NOT") { CmpOp::IsNotNull } else { CmpOp::IsNull };
            self.expect_kw("NULL")?;
            return Ok(Expr::Cmp { left, op, right: ValueExpr::Literal(Value::Null) });
        }
        let op = if self.eat_kw("IN") {
            CmpOp::In
        } else if self.eat_kw("CONTAINS") {
            CmpOp::Contains
        } else if self.eat_kw("STARTS") {
            self.expect_kw("WITH")?;
            CmpOp::StartsWith
        } else if self.eat_kw("ENDS") {
            self.expect_kw("WITH")?;
            CmpOp::EndsWith
        } else if self.eat("<>") {
            CmpOp::Ne
        } else if self.eat("<=") {
            CmpOp::Le
        } else if self.eat(">=") {
            CmpOp::Ge
        } else if self.eat("=") {
            CmpOp::Eq
        } else if self.eat("<") {
            CmpOp::Lt
        } else if self.eat(">") {
            CmpOp::Gt
        } else {
            return Err(err("unsupported_cypher", "expected comparison"));
        };
        let right = self.value()?;
        Ok(Expr::Cmp { left, op, right })
    }

    fn value(&mut self) -> Result<ValueExpr, ParseError> {
        self.skip_ws();
        if self.eat("[") {
            let mut items = Vec::new();
            if !self.src[self.pos..].starts_with(']') {
                loop {
                    items.push(self.value()?);
                    if self.eat("]") {
                        break;
                    }
                    if !self.eat(",") {
                        return Err(err("unsupported_cypher", "expected , or ]"));
                    }
                }
            } else {
                self.pos += 1;
            }
            return Ok(ValueExpr::List(items));
        }
        if self.eat("$") {
            return Ok(ValueExpr::Param(self.ident()?));
        }
        if self.src[self.pos..].starts_with('\'') || self.src[self.pos..].starts_with('"') {
            let quote = self.src.as_bytes()[self.pos];
            self.pos += 1;
            let start = self.pos;
            while self.pos < self.src.len() && self.src.as_bytes()[self.pos] != quote {
                self.pos += 1;
            }
            if self.pos == self.src.len() {
                return Err(err("unsupported_cypher", "unterminated string"));
            }
            let s = self.src[start..self.pos].to_string();
            self.pos += 1;
            return Ok(ValueExpr::Literal(Value::String(s)));
        }
        if self.pos < self.src.len()
            && (self.src.as_bytes()[self.pos].is_ascii_digit()
                || (self.src.as_bytes()[self.pos] == b'-'
                    && self.pos + 1 < self.src.len()
                    && self.src.as_bytes()[self.pos + 1].is_ascii_digit()))
        {
            let start = self.pos;
            if self.src.as_bytes()[self.pos] == b'-' {
                self.pos += 1;
            }
            while self.pos < self.src.len()
                && (self.src.as_bytes()[self.pos].is_ascii_digit()
                    || self.src.as_bytes()[self.pos] == b'.')
            {
                self.pos += 1;
            }
            let raw = &self.src[start..self.pos];
            let v = if raw.contains('.') {
                Value::from(raw.parse::<f64>().unwrap_or(0.0))
            } else {
                Value::from(raw.parse::<i64>().unwrap_or(0))
            };
            return Ok(ValueExpr::Literal(v));
        }
        if self.eat_kw("true") {
            return Ok(ValueExpr::Literal(Value::Bool(true)));
        }
        if self.eat_kw("false") {
            return Ok(ValueExpr::Literal(Value::Bool(false)));
        }
        let var = self.ident()?;
        if self.eat(".") {
            Ok(ValueExpr::Prop {
                var,
                prop: self.ident()?,
            })
        } else {
            Ok(ValueExpr::Var(var))
        }
    }

    fn return_item(&mut self) -> Result<ReturnItem, ParseError> {
        if self.eat_kw("count") {
            if !self.eat("(") {
                return Err(err("unsupported_cypher", "expected ("));
            }
            let distinct = self.eat_kw("DISTINCT");
            let arg = if !distinct && self.eat("*") {
                CountArg::Star
            } else {
                let var = self.ident()?;
                if self.eat(".") {
                    CountArg::Prop {
                        var,
                        prop: self.ident()?,
                    }
                } else {
                    CountArg::Var(var)
                }
            };
            if !self.eat(")") {
                return Err(err("unsupported_cypher", "expected )"));
            }
            if distinct {
                return Ok(ReturnItem::Agg { func: AggFn::CountDistinct, arg });
            }
            return Ok(ReturnItem::Count { arg });
        }
        for func in [AggFn::Min, AggFn::Max, AggFn::Sum, AggFn::Avg, AggFn::Collect] {
            let start = self.pos;
            if !self.eat_kw(func.name()) {
                continue;
            }
            if !self.eat("(") {
                self.pos = start;
                break;
            }
            let var = self.ident()?;
            let arg = if self.eat(".") { CountArg::Prop { var, prop: self.ident()? } } else { CountArg::Var(var) };
            if !self.eat(")") {
                return Err(err("unsupported_cypher", "expected )"));
            }
            return Ok(ReturnItem::Agg { func, arg });
        }
        let var = self.ident()?;
        if self.eat(".") {
            Ok(ReturnItem::Prop {
                var,
                prop: self.ident()?,
            })
        } else {
            Ok(ReturnItem::Var(var))
        }
    }
}
