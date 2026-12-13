with dates as (

    select * from {{ ref('stg_dates') }}

)

select
    date_key,
    date_day,
    year,
    quarter,
    month,
    month_name,
    month_short,
    year_month,
    month_start_date,
    day_of_month,
    day_of_week,
    day_name,
    is_weekend,
    week_of_year
from dates
