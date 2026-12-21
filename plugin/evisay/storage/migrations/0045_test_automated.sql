-- A test can be automated elsewhere. A property of the test, not a mark or a status: it changes nothing about runs.
ALTER TABLE tests
  ADD COLUMN automated_at timestamptz,
  ADD COLUMN automated_by uuid REFERENCES users(id),
  ADD COLUMN automated_ref text;
