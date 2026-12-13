-- `date_key` se deja como entero inferido por el seed para evitar casts
-- específicos de motor; en BigQuery será INT64 y en DuckDB BIGINT.
with source as (

    select * from {{ ref('raw_dates') }}

),

renamed as (

    select
        date_key,
        cast(date_day as date) as date_day,
        year,
        quarter,
        month,
        cast(month_name as string) as month_name,
        cast(month_short as string) as month_short,
        cast(year_month as string) as year_month,
        cast(month_start_date as date) as month_start_date,
        day_of_month,
        day_of_week,
        cast(day_name as string) as day_name,
        cast(is_weekend as boolean) as is_weekend,
        week_of_year

    from source

)

select * from renamed
