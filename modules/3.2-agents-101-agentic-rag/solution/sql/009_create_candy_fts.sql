alter table public.candy_embeddings
    add column if not exists search_tsv tsvector
    generated always as (
        setweight(to_tsvector('english', coalesce(product_name, '')), 'A')
        || setweight(to_tsvector('english', coalesce(brands, '')), 'B')
        || setweight(to_tsvector('english', coalesce(categories, '')), 'C')
        || setweight(to_tsvector('english', coalesce(embedding_text, '')), 'D')
    ) stored;

create index if not exists candy_embeddings_search_tsv_idx
    on public.candy_embeddings
    using gin (search_tsv);
