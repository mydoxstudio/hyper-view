import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_hyper_view.db")
os.environ.setdefault("PRIVATE_API_KEY", "test-private-key")
os.environ.setdefault("INGEST_API_KEY", "test-ingest-key")
os.environ.setdefault("ENVIRONMENT", "test")
