with products as (

    select * from {{ ref('stg_products') }}

),

keyed as (

    select
        row_number() over (order by product_id) as product_key,
        product_id,
        product_name,
        category,
        subcategory,
        unit_cost,
        unit_price,
        launch_date,
        is_active
    from products

)

select * from keyed
