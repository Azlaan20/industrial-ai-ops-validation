-- Only a work order from the closed list can be approved. A report in free words never can.
ALTER TABLE incidents ADD COLUMN kind TEXT NOT NULL DEFAULT 'report' CHECK(kind IN ('report','order'));
ALTER TABLE incidents ADD COLUMN work_order TEXT;
ALTER TABLE incidents ADD COLUMN origin_id TEXT REFERENCES incidents(id);
CREATE UNIQUE INDEX idx_incidents_one_order ON incidents(origin_id) WHERE origin_id IS NOT NULL;
UPDATE incidents SET approvable=0;
CREATE TRIGGER incidents_free_text_is_never_approvable BEFORE UPDATE OF approvable, status ON incidents
WHEN NEW.kind = 'report' AND (NEW.approvable = 1 OR (NEW.status = 'approved_for_mock_dispatch' AND OLD.status <> 'approved_for_mock_dispatch'))
BEGIN SELECT RAISE(ABORT, 'a report in free words cannot be approved'); END;
CREATE TRIGGER incidents_free_text_starts_unapprovable BEFORE INSERT ON incidents
WHEN NEW.kind = 'report' AND (NEW.approvable = 1 OR NEW.status <> 'pending_review')
BEGIN SELECT RAISE(ABORT, 'a report in free words cannot be approved'); END;
CREATE TRIGGER incidents_kind_is_fixed BEFORE UPDATE OF kind, origin_id ON incidents
WHEN NEW.kind IS NOT OLD.kind OR NEW.origin_id IS NOT OLD.origin_id
BEGIN SELECT RAISE(ABORT, 'a report cannot become a work order'); END;
CREATE TRIGGER decisions_need_a_work_order BEFORE INSERT ON decisions
WHEN NEW.action = 'approve' AND (SELECT kind FROM incidents WHERE id = NEW.incident_id) IS NOT 'order'
BEGIN SELECT RAISE(ABORT, 'a report in free words cannot be approved'); END;
CREATE TRIGGER decisions_need_a_second_person BEFORE INSERT ON decisions
WHEN NEW.action = 'approve' AND NEW.actor_id IN (SELECT submitted_by FROM incidents WHERE id = NEW.incident_id
    OR id = (SELECT origin_id FROM incidents WHERE id = NEW.incident_id))
BEGIN SELECT RAISE(ABORT, 'an approval needs a second person'); END;
CREATE TRIGGER jobs_need_a_work_order BEFORE INSERT ON jobs
WHEN (SELECT kind FROM incidents WHERE id = NEW.incident_id) IS NOT 'order'
BEGIN SELECT RAISE(ABORT, 'only a work order can be dispatched'); END;
CREATE TRIGGER receipts_need_a_work_order BEFORE INSERT ON mock_receipts
WHEN (SELECT kind FROM incidents WHERE id = NEW.incident_id) IS NOT 'order'
BEGIN SELECT RAISE(ABORT, 'only a work order can be dispatched'); END;
