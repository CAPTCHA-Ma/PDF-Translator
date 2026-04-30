#!/usr/bin/env python3
"""Entry point for the PDF Reader application."""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=True)
