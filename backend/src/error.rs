use crate::domain::Issue;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::Json;
use serde::Serialize;

#[derive(Debug, Clone, Serialize)]
pub struct ErrorBody {
    pub error: String,
    pub message: String,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub issues: Vec<Issue>,
}

#[derive(Debug, thiserror::Error)]
pub enum AppError {
    #[error("{message}")]
    Api {
        status: StatusCode,
        error: String,
        message: String,
        issues: Vec<Issue>,
    },
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

impl AppError {
    pub fn not_found(message: impl Into<String>) -> Self {
        Self::Api {
            status: StatusCode::NOT_FOUND,
            error: "not_found".into(),
            message: message.into(),
            issues: vec![],
        }
    }

    pub fn validation(issues: Vec<Issue>) -> Self {
        let n = issues.iter().filter(|i| i.severity == "error").count();
        Self::Api {
            status: StatusCode::BAD_REQUEST,
            error: "validation_failed".into(),
            message: format!("{n} validation issues"),
            issues,
        }
    }

    pub fn conflict(code: &str, message: impl Into<String>) -> Self {
        Self::Api {
            status: StatusCode::CONFLICT,
            error: code.into(),
            message: message.into(),
            issues: vec![],
        }
    }

    pub fn store_unavailable(message: impl Into<String>) -> Self {
        Self::Api {
            status: StatusCode::BAD_GATEWAY,
            error: "store_unavailable".into(),
            message: message.into(),
            issues: vec![],
        }
    }

    pub fn precondition(message: impl Into<String>) -> Self {
        Self::Api {
            status: StatusCode::PRECONDITION_FAILED,
            error: "precondition_failed".into(),
            message: message.into(),
            issues: vec![],
        }
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        match self {
            AppError::Api {
                status,
                error,
                message,
                issues,
            } => (status, Json(ErrorBody { error, message, issues })).into_response(),
            AppError::Internal(err) => (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(ErrorBody {
                    error: "internal".into(),
                    message: err.to_string(),
                    issues: vec![],
                }),
            )
                .into_response(),
        }
    }
}

pub type AppResult<T> = Result<T, AppError>;
