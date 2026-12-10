select
    code,
    product_name,
    brands,
    categories,
    categories_tags,
    food_groups_tags,
    allergens_tags,
    traces_tags,
    nutriscore_grade,
    availability,
    embedding_text,
    1 - (embedding <=> %s::vector) as similarity
from public.candy_embeddings
order by embedding <=> %s::vector
limit %s;
