select
    count(*) as row_count,
    count(*) filter (where embedding_dimensions = 1536) as rows_with_expected_dimensions,
    count(*) filter (where vector_dims(embedding) = 1536) as vectors_with_expected_dimensions,
    min(source_updated_at) as oldest_source_updated_at,
    max(source_updated_at) as newest_source_updated_at
from public.candy_embeddings;
