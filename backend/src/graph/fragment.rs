use serde_json::{Map, Value};

/// PuppyGraph 노드 ID를 가리키는 스토어 속성 이름.
pub const NODE_ID: &str = "id()";

/// 스토어 이름으로 rewrite된 읽기 패턴. 노드 i와 i+1 사이에 rels[i]가 있다.
#[derive(Debug, Clone, Default)]
pub struct StoreFragment {
    pub nodes: Vec<FragNode>,
    pub rels: Vec<FragRel>,
    pub filters: Vec<FragFilter>,
    /// `filters`와 `AND`로 묶이는 조건 트리.
    pub conditions: Vec<FragCond>,
    /// 입력 행. `i`는 입력 행 번호이고 나머지 키는 `FragValue::Row`가 가리킨다.
    pub rows: Vec<Map<String, Value>>,
    pub limit: usize,
    /// 비어 있지 않으면 행 대신 그룹 집계 결과를 돌려준다.
    pub aggregates: Vec<FragAgg>,
    pub order: Option<FragOrder>,
}

#[derive(Debug, Clone)]
pub struct FragOrder {
    pub target: FragTarget,
    pub prop: String,
    pub desc: bool,
}

#[derive(Debug, Clone)]
pub struct FragNode {
    pub id: usize,
    pub label: String,
    pub props: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct FragRel {
    pub rel_type: String,
    pub dir: FragDir,
    pub hops: Option<(u8, u8)>,
    pub props: Option<Vec<String>>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FragDir {
    Out,
    In,
    Undirected,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FragTarget {
    Node(usize),
    Rel(usize),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FragOp {
    Eq,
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
pub enum FragValue {
    Const(Value),
    /// `YYYY-MM-DD` 문자열.
    Date(String),
    Row(String),
}

#[derive(Debug, Clone)]
pub enum FragCond {
    Cmp(FragFilter),
    Not(FragFilter),
    And(Vec<FragCond>),
    Or(Vec<FragCond>),
}

#[derive(Debug, Clone)]
pub struct FragFilter {
    pub target: FragTarget,
    pub prop: String,
    pub op: FragOp,
    pub value: FragValue,
}

#[derive(Debug, Clone)]
pub enum FragAgg {
    /// 묶는 속성.
    Key(FragTarget, String),
    Count(Option<(FragTarget, String)>),
    CountDistinct(FragTarget, Option<String>),
    Func(&'static str, FragTarget, String),
}

#[derive(Debug, Clone, Default)]
pub struct FragRow {
    pub input: usize,
    pub nodes: Vec<(usize, Map<String, Value>)>,
    pub rels: Vec<(usize, Vec<Map<String, Value>>)>,
}
