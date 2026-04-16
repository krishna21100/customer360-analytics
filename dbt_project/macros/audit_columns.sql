{% macro audit_columns() %}
    current_timestamp as loaded_at,
    '{{ this.name }}' as source_system
{% endmacro %}
