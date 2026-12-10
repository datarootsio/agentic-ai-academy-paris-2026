with semantic as (
    select
        code,
        row_number() over (order by embedding <=> %(qvec)s::vector) as rank
    from public.candy_embeddings
    order by embedding <=> %(qvec)s::vector
    limit %(arm_limit)s
),
lexical as (
    select
        code,
        row_number() over (order by ts_rank_cd(search_tsv, query) desc) as rank
    from public.candy_embeddings,
         websearch_to_tsquery('english', %(qtext)s) as query
    where search_tsv @@ query
    order by ts_rank_cd(search_tsv, query) desc
    limit %(arm_limit)s
),
fused as (
    select
        code,
        sum(score) as rrf_score,
        max(semantic_rank) as semantic_rank,
        max(lexical_rank) as lexical_rank
    from (
        select
            code,
            %(w_semantic)s::float / (%(rrf_k)s + rank) as score,
            rank as semantic_rank,
            null::bigint as lexical_rank
        from semantic
        union all
        select
            code,
            %(w_lexical)s::float / (%(rrf_k)s + rank) as score,
            null::bigint as semantic_rank,
            rank as lexical_rank
        from lexical
    ) parts
    group by code
)
select
    e.code,
    e.product_name,
    e.brands,
    e.categories,
    e.categories_tags,
    e.food_groups_tags,
    e.allergens_tags,
    e.traces_tags,
    e.nutriscore_grade,
    e.availability,
    e.embedding_text,
    inv.price_cents,
    inv.stock_quantity,
    inv.pickup_available,
    inv.aisle,
    f.rrf_score,
    f.semantic_rank,
    f.lexical_rank
from fused f
join public.candy_embeddings e on e.code = f.code
left join public.candy_inventory inv on inv.code = f.code
order by f.rrf_score desc
limit %(candidate_count)s;
