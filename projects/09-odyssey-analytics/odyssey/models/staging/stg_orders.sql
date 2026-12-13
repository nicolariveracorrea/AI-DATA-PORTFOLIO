with source as (

    select * from {{ ref('raw_orders') }}

),

renamed as (

    select
        cast(order_id as string) as order_id,
        cast(customer_id as string) as customer_id,
        cast(order_date as date) as order_date,
        cast(lower(trim(order_status)) as string) as order_status,
        cast(lower(trim(channel)) as string) as channel,
        cast(shipping_cost as numeric) as shipping_cost,
        cast(upper(trim(currency)) as string) as currency

    from source

)

select * from renamed
