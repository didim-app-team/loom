use loom_backend::api;
use loom_backend::persist::SqliteStore;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "loom_backend=info,tower_http=info".into()),
        )
        .init();
    let url = std::env::var("LOOM_METADATA_URL").unwrap_or_else(|_| "sqlite:loom.db".into());
    let store = SqliteStore::connect(&url).await?;
    let app = api::router(store);
    let addr = std::env::var("LOOM_LISTEN").unwrap_or_else(|_| "127.0.0.1:8080".into());
    let listener = tokio::net::TcpListener::bind(&addr).await?;
    tracing::info!("listening on {addr}");
    axum::serve(listener, app).await?;
    Ok(())
}
