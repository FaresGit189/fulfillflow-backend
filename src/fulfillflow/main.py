from fulfillflow.modules.organizations.router import router as organizations_router

from fastapi import FastAPI

app = FastAPI(
    title="FulfillFlow API",
    version="0.1.0",
)

@app.get("/health")
def health_check():
    return {"status": "ok"}

app.include_router(organizations_router)
