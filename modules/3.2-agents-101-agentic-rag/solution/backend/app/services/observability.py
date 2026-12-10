import os
from contextlib import contextmanager
from typing import Any, Literal, Generator, Union
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from backend/.env
backend_dir = Path(__file__).resolve().parents[2]
load_dotenv(dotenv_path=backend_dir / ".env")

langfuse = None
propagate_attributes = None

try:
    from langfuse import Langfuse, propagate_attributes
    
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    host = os.environ.get("LANGFUSE_HOST", "http://localhost:3000")
    
    if public_key and secret_key:
        langfuse = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host
        )
        print("Langfuse tracing successfully initialized in production app.")
    else:
        print("Langfuse tracing disabled in production app (missing keys).")
except ImportError:
    print("Langfuse package not installed. Tracing disabled in production app.")


@contextmanager
def trace_observation(
    name: str,
    as_type: Literal['generation', 'embedding', 'span', 'agent', 'tool', 'chain', 'retriever', 'evaluator', 'guardrail'] = 'span',
    **kwargs: Any
) -> Generator[Union[Any, None], None, None]:
    """Context manager to wrap a block of code and record it as a Langfuse observation."""
    if langfuse:
        # Resolve model if passed under kwargs
        try:
            with langfuse.start_as_current_observation(name=name, as_type=as_type, **kwargs) as obs:
                yield obs
        except Exception as e:
            # Propagate the exception, but log it on the span first if needed
            raise e
    else:
        yield None


@contextmanager
def propagate_session(session_id: str | None, user_id: str | None = None) -> Generator[None, None, None]:
    """Context manager to propagate session attributes to child observations."""
    if langfuse and propagate_attributes and session_id:
        with propagate_attributes(session_id=session_id, user_id=user_id):
            yield
    else:
        yield
