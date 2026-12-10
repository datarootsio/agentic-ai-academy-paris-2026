create index if not exists candy_embeddings_embedding_hnsw_idx
    on public.candy_embeddings
    using hnsw (embedding vector_cosine_ops);

create index if not exists candy_embeddings_availability_cadence_idx
    on public.candy_embeddings ((availability ->> 'cadence'));

create index if not exists candy_embeddings_categories_tags_idx
    on public.candy_embeddings
    using gin (categories_tags);

create index if not exists candy_embeddings_allergens_tags_idx
    on public.candy_embeddings
    using gin (allergens_tags);
