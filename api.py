from fastapi import FastAPI
from scanner import run

app = FastAPI()

@app.get("/")
def home():
    return {"message": "Crypto Scanner API running"}

@app.get("/scan")
def scan_market():
    result = run()
    return result