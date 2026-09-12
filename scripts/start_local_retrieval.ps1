param(
    [string]$EmbeddingModel = "BAAI/bge-small-zh-v1.5",
    [string]$RerankerModel = "BAAI/bge-reranker-base",
    [int]$Port = 8001
)

$env:RPA_LOCAL_EMBEDDING_MODEL = $EmbeddingModel
$env:RPA_LOCAL_RERANKER_MODEL = $RerankerModel
$env:RPA_LOCAL_PORT = "$Port"
$env:RPA_LOCAL_DEVICE = if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { "cuda" } else { "cpu" }

python scripts/local_retrieval_server.py
