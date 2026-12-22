-- Last line of defence below the application: no job for an incident that policy does not allow to be approved.
CREATE TRIGGER jobs_need_approvable_incident BEFORE INSERT ON jobs
WHEN (SELECT approvable FROM incidents WHERE id = NEW.incident_id) IS NOT 1
BEGIN SELECT RAISE(ABORT, 'policy does not allow approval of this incident'); END;
CREATE TRIGGER jobs_need_an_approval BEFORE INSERT ON jobs
WHEN NOT EXISTS (SELECT 1 FROM decisions WHERE id = NEW.decision_id AND incident_id = NEW.incident_id AND action = 'approve')
BEGIN SELECT RAISE(ABORT, 'a job needs an approval decision for the same incident'); END;
