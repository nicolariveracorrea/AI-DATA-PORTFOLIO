with customers as (

    select * from {{ ref('stg_customers') }}

),

keyed as (

    select
        row_number() over (order by customer_id) as customer_key,
        customer_id,
        full_name,
        email,
        country,
        city,
        segment,
        signup_date,
        is_active
    from customers

)

select * from keyed
