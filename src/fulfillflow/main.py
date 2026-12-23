cat > src/fulfillflow/main.py <<'EOF'
from fastapi import FastAPI

app = FastAPI(
    title="FulfillFlow API",
    version="0.1.0",
)

@app.get("/health")
def health_check():
    return {"status": "ok"}
EOF
