-- System Integrations: a test step may act in the system an integration hands work to (steps carry `system`, the
-- integration's name); a recorded step keeps it.
ALTER TABLE run_steps ADD COLUMN IF NOT EXISTS system text;
