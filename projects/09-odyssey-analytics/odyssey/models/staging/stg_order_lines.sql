with source as (

    select * from {{ ref('raw_order_lines') }}

),

renamed as (

    select
        cast(order_line_id as string) as order_line_id,
        cast(order_id as string) as order_id,
        cast(product_id as string) as product_id,
        quantity,
        cast(unit_price as numeric) as unit_price,
        cast(discount_pct as numeric) as discount_pct,
        cast(tax_pct as numeric) as tax_pct

    from source

)

select * from renamed
