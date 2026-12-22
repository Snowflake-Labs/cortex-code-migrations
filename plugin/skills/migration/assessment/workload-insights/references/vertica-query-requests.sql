-- Run with vsql so the output is a CSV the reader accepts:
--   vsql -h <host> -U <user> -d <database> -A -F ',' -P footer=off -f vertica-query-requests.sql -o query_requests.csv
-- The statement text (request) is deliberately not selected.
SELECT
    session_id,
    request_id,
    user_name,
    request_type,
    success,
    '"' || REPLACE(search_path::VARCHAR(1000), '"', '""') || '"' AS search_path,
    start_timestamp,
    end_timestamp,
    request_duration_ms
FROM v_monitor.query_requests
WHERE is_executing = FALSE;
