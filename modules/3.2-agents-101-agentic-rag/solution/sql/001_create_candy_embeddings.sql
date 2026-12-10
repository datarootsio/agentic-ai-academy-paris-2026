create extension if not exists vector;

create table if not exists public.candy_embeddings (
    code text primary key,
    product_name text,
    brands text,
    categories text,
    categories_tags text[],
    food_groups_tags text[],
    allergens_tags text[],
    traces_tags text[],
    nutriscore_grade text,
    availability jsonb,
    embedding_text text not null,
    embedding_token_count integer not null,
    embedding_was_truncated boolean not null default false,
    embedding_model text not null,
    embedding_deployment text not null,
    embedding_dimensions integer not null,
    embedding vector(1536) not null,
    source_updated_at timestamptz not null default now(),
    created_at timestamptz not null default now(),
    constraint candy_embeddings_expected_dimensions
        check (
            embedding_dimensions = 1536
            and vector_dims(embedding) = 1536
        )
);
