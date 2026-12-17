-- An execution can be cancelled (with a reason) and reopened.
ALTER TABLE executions DROP CONSTRAINT IF EXISTS executions_status_check;
ALTER TABLE executions ADD CONSTRAINT executions_status_check CHECK (status IN ('open','finished','cancelled'));
ALTER TABLE executions ADD COLUMN cancel_reason text;
