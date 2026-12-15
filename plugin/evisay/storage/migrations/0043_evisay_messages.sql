-- The project is now called Evisay (formerly Assay). The two messages the database itself writes name the command
-- people type: they say `evisay` now. Only the message text changes; the function names stay assay_* (renaming them
-- gains nothing and would break a database an older version still uses).

CREATE OR REPLACE FUNCTION assay_check_archived(pid uuid) RETURNS void LANGUAGE plpgsql STABLE AS $$
DECLARE
  p record;
BEGIN
  IF pid IS NULL THEN
    RETURN;
  END IF;
  SELECT key, archive_note INTO p FROM projects WHERE id = pid AND archived_at IS NOT NULL;
  IF FOUND THEN
    RAISE EXCEPTION USING ERRCODE = 'AY001',
      MESSAGE = format('project %s is archived (%s); unarchive it with: evisay project unarchive %s',
                       p.key, coalesce(p.archive_note, 'no note'), p.key);
  END IF;
END
$$;

CREATE OR REPLACE FUNCTION assay_refuse_retired() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  i record;
BEGIN
  IF assay_guards_bypassed() THEN
    RETURN NEW;
  END IF;
  SELECT id, retire_note INTO i FROM knowledge_items WHERE id = NEW.item_id AND retired_at IS NOT NULL;
  IF FOUND THEN
    RAISE EXCEPTION USING ERRCODE = 'AY002',
      MESSAGE = format('knowledge item %s is retired (%s); unretire it with: evisay kb unretire %s',
                       i.id, coalesce(i.retire_note, 'no note'), i.id);
  END IF;
  RETURN NEW;
END
$$;
