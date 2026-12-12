from fastapi import FastAPI

app = FastAPI(title="Seller foundation", docs_url=None, redoc_url=None, openapi_url=None)

@app.get("/health")
def health():
    return {"status": "ok"}
