"""Seed demo data for a friendly first-run experience.

Usage:  python -m app.seed
"""
from datetime import date, timedelta

from . import create_app
from .extensions import db
from .models import Project, ProjectTemplate, Tag, Task, TimeEntry, utcnow


def seed() -> None:
    app = create_app()
    with app.app_context():
        if Task.query.first():
            print("Data already present — skipping seed.")
            return

        work = Project(name="Work", color="#4f46e5")
        home = Project(name="Home", color="#22c55e")
        db.session.add_all([work, home])

        urgent = Tag(name="urgent", color="#ef4444")
        deep = Tag(name="deep-work", color="#0ea5e9")
        db.session.add_all([urgent, deep])
        db.session.flush()

        t1 = Task(
            title="Ship TimeTicket MVP",
            notes="Tasks, timers, pomodoro, reports.",
            definition_of_done="Deployed in Docker; MVP features work end to end.",
            project_id=work.id,
            priority=3,
            estimate_minutes=120,
            due_date=date.today() + timedelta(days=1),
            tags=[urgent, deep],
        )
        t2 = Task(title="Write project README", project_id=work.id, estimate_minutes=30)
        t3 = Task(title="Grocery shopping", project_id=home.id, priority=1)
        db.session.add_all([t1, t2, t3])
        db.session.flush()

        # A finished time block on t1 so reports have something to show.
        start = utcnow() - timedelta(hours=2)
        db.session.add(
            TimeEntry(task_id=t1.id, start_at=start, end_at=start + timedelta(minutes=45))
        )

        db.session.add(
            ProjectTemplate(
                name="Client onboarding",
                content=(
                    "# Client onboarding\n\n"
                    "- [ ] Kick-off call @meeting p1 ~1h\n"
                    "  dod: Goals and timeline agreed\n"
                    "- [ ] Collect assets & access @setup ~30m\n"
                    "- [ ] Draft plan @planning p2\n"
                    "- [ ] Review with client @review\n"
                ),
            )
        )

        db.session.commit()
        print("Seeded demo data.")


if __name__ == "__main__":
    seed()
