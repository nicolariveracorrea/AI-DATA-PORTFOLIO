-- Guardrail de aritmética financiera: los importes deben cuadrar al céntimo.
select *
from {{ ref('fct_ventas') }}
where quantity <= 0
   or gross_amount < 0
   or discount_amount < 0
   or net_amount < 0
   or tax_amount < 0
   or cost_amount < 0
   or abs(net_amount - (gross_amount - discount_amount)) > 0.01
   or abs(gross_margin - (net_amount - cost_amount)) > 0.01
   or abs(margin_pct - (gross_margin / nullif(net_amount, 0))) > 0.0002
