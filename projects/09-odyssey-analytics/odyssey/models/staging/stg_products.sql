with source as (

    select * from {{ ref('raw_products') }}

),

renamed as (

    select
        cast(product_id as string) as product_id,
        cast(trim(product_name) as string) as product_name,
        cast(trim(category) as string) as category,
        cast(trim(subcategory) as string) as subcategory,
        cast(unit_cost as numeric) as unit_cost,
        cast(unit_price as numeric) as unit_price,
        cast(launch_date as date) as launch_date,
        cast(is_active as boolean) as is_active

    from source

)

select * from renamed
