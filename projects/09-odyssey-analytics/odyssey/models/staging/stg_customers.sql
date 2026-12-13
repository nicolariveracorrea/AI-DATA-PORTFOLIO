with source as (

    select * from {{ ref('raw_customers') }}

),

renamed as (

    select
        cast(customer_id as string) as customer_id,
        cast(trim(first_name) as string) as first_name,
        cast(trim(last_name) as string) as last_name,
        cast(first_name || ' ' || last_name as string) as full_name,
        cast(lower(trim(email)) as string) as email,
        cast(upper(trim(country)) as string) as country,
        cast(trim(city) as string) as city,
        cast(trim(segment) as string) as segment,
        cast(signup_date as date) as signup_date,
        cast(is_active as boolean) as is_active

    from source

)

select * from renamed
