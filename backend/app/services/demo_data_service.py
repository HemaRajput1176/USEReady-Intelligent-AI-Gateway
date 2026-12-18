"""Idempotent 100-student Indian Demo Dataset generator & persistent Demo Mode service."""

from datetime import datetime, timezone
import re
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.demo import DemoBatchRecord, DemoStudentProfile, DemoSystemSetting

FIRST_45_STUDENTS = [
    "Aarush Khandelwal",
    "Akash Badgoti",
    "Arihant Jain",
    "Arjun Yadav",
    "Aryan Mathur",
    "Ashish",
    "Ayan Khan Joiya",
    "Chaahit Sharma",
    "Chandrakant Barik",
    "Daniyal Aftab",
    "Dheeraj Choudhary",
    "Divyank Parihar",
    "Harshvardhan Singh Moyal",
    "Hema Rajput",
    "Hemant Kumar",
    "Hitesh Rathore",
    "Ishika Karnik",
    "Jatin Kumar",
    "Juhi Purohit",
    "Khushi Akar",
    "Khushwant Mehra",
    "Kulwant Singh",
    "Lalit Kumar",
    "Lokesh Bohra",
    "Mahesh Singh",
    "Manan Jain",
    "Manish Bheenchar",
    "Nikita Nagal",
    "Nitin Saini",
    "Prince Dadhich",
    "Rahul Jangid",
    "Rahul Raj",
    "Romya Jain",
    "Sakshi Shekhawat",
    "Sanjay Dhakar",
    "Shabbir Khan",
    "Siddhi Sambhav",
    "Sonu",
    "Tanvi Mangal",
    "Tanvi Saini",
    "Tisha Gurjar",
    "Vikram Solanki",
    "Vinay Singhal",
    "Vishal Ghasoliya",
    "Vivaan Tak",
]

NEXT_55_STUDENTS = [
    "Aditya Sharma",
    "Ananya Verma",
    "Rohan Mehta",
    "Priya Choudhary",
    "Kartik Joshi",
    "Neha Gupta",
    "Devansh Rathore",
    "Simran Kaur",
    "Yash Agarwal",
    "Aditi Singh",
    "Mohit Saini",
    "Riya Bansal",
    "Abhishek Mishra",
    "Shreya Nair",
    "Kunal Patel",
    "Pooja Yadav",
    "Saurabh Tiwari",
    "Mehak Arora",
    "Gaurav Chouhan",
    "Anjali Kumari",
    "Varun Saxena",
    "Nandini Rao",
    "Deepak Shekhawat",
    "Isha Malhotra",
    "Pranav Kulkarni",
    "Komal Jaiswal",
    "Manav Bhatia",
    "Sneha Das",
    "Ritesh Pandey",
    "Muskan Khan",
    "Harshit Goyal",
    "Divya Sharma",
    "Nikhil Solanki",
    "Kavya Iyer",
    "Aman Kumar",
    "Palak Jain",
    "Siddharth Verma",
    "Bhavya Meena",
    "Abhinav Singh",
    "Swati Rathore",
    "Raj Mehta",
    "Shivani Gupta",
    "Vanshika Joshi",
    "Tushar Beniwal",
    "Mansi Agarwal",
    "Akshay Patil",
    "Sanya Kapoor",
    "Raghav Choudhary",
    "Sahil Khan",
    "Anushka Mishra",
    "Dhruv Bhatnagar",
    "Payal Saini",
    "Naveen Reddy",
    "Aarohi Desai",
    "Vivek Tripathi",
]

ALL_100_STUDENTS = FIRST_45_STUDENTS + NEXT_55_STUDENTS

DEMO_ORGANIZATIONS = [
    "NovaTech Solutions",
    "CloudMatrix Technologies",
    "DataSphere Labs",
    "Vertex AI Systems",
]

DEMO_COLLEGES = [
    "Apex Institute of Technology",
    "Horizon Engineering College",
    "Indus Valley Technical University",
    "Surya Institute of Engineering",
    "Vanguard School of Computing",
]

DEMO_BRANCHES = [
    "Computer Science Engineering",
    "Artificial Intelligence & Data Science",
    "Information Technology",
    "Electronics & Communication",
    "Electrical Engineering",
    "Mechanical Engineering",
]

DEMO_YEARS = ["1st Year", "2nd Year", "3rd Year", "4th Year"]
DEMO_ROLES = ["owner", "admin", "developer", "viewer"]


def _make_unique_gmail(name: str, index: int, used: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]", "", name.lower()) or f"student{index + 1}"
    candidate = f"{slug}@gmail.com"
    if candidate not in used:
        used.add(candidate)
        return candidate
    suffix = 2
    while f"{slug}{suffix:02d}@gmail.com" in used:
        suffix += 1
    final = f"{slug}{suffix:02d}@gmail.com"
    used.add(final)
    return final


class DemoDataService:
    """Manages persistent Demo Mode and the 100-student synthetic dataset."""

    @staticmethod
    async def get_or_create_setting(session: AsyncSession) -> DemoSystemSetting:
        setting = await session.get(DemoSystemSetting, 1)
        if setting is None:
            setting = DemoSystemSetting(
                id=1,
                demo_mode_enabled=False,
                updated_at=datetime.now(timezone.utc),
            )
            session.add(setting)
            await session.flush()
        return setting

    @staticmethod
    async def get_status(session: AsyncSession) -> dict:
        setting = await DemoDataService.get_or_create_setting(session)
        total_students = (
            await session.execute(select(func.count()).select_from(DemoStudentProfile))
        ).scalar_one()

        counts_rows = (
            await session.execute(
                select(DemoBatchRecord.record_type, func.count())
                .group_by(DemoBatchRecord.record_type)
            )
        ).all()
        related_counts = {rtype: int(cnt) for rtype, cnt in counts_rows}

        return {
            "demo_mode_enabled": setting.demo_mode_enabled,
            "active_batch_id": setting.active_batch_id,
            "last_generated_at": (
                setting.last_generated_at.isoformat() if setting.last_generated_at else None
            ),
            "total_demo_users": int(total_students),
            "organization_count": related_counts.get("organization", 0),
            "related_record_counts": related_counts,
        }

    @staticmethod
    async def set_demo_mode(
        session: AsyncSession, enabled: bool, actor: str
    ) -> dict:
        setting = await DemoDataService.get_or_create_setting(session)
        setting.demo_mode_enabled = enabled
        setting.updated_by = actor[:120]
        setting.updated_at = datetime.now(timezone.utc)
        await session.flush()
        return await DemoDataService.get_status(session)

    @staticmethod
    async def generate_demo_dataset(session: AsyncSession, actor: str) -> dict:
        setting = await DemoDataService.get_or_create_setting(session)
        existing_count = (
            await session.execute(select(func.count()).select_from(DemoStudentProfile))
        ).scalar_one()

        if existing_count >= 100 and setting.active_batch_id:
            status_data = await DemoDataService.get_status(session)
            status_data["already_exists"] = True
            return status_data

        batch_id = f"demo-batch-{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc)
        used_emails: set[str] = set()

        for idx, full_name in enumerate(ALL_100_STUDENTS):
            org_name = DEMO_ORGANIZATIONS[idx % len(DEMO_ORGANIZATIONS)]
            role = "owner" if idx < 4 else DEMO_ROLES[(idx % 3) + 1]
            status = (
                "active"
                if idx % 10 != 0
                else ("pending_invite" if idx % 20 == 0 else "disabled")
            )
            email = _make_unique_gmail(full_name, idx, used_emails)
            session.add(
                DemoStudentProfile(
                    demo_batch_id=batch_id,
                    is_demo=True,
                    data_source="demo_generator",
                    full_name=full_name,
                    display_email=email,
                    college_name=DEMO_COLLEGES[idx % len(DEMO_COLLEGES)],
                    academic_branch=DEMO_BRANCHES[idx % len(DEMO_BRANCHES)],
                    academic_year=DEMO_YEARS[idx % len(DEMO_YEARS)],
                    organization_name=org_name,
                    assigned_role=role,
                    account_status=status,
                    created_at=now,
                )
            )

        # Track 4 demo organizations & realistic SaaS module records in demo_batch_records
        for org_name in DEMO_ORGANIZATIONS:
            session.add(
                DemoBatchRecord(
                    demo_batch_id=batch_id,
                    record_type="organization",
                    record_id=f"org-{org_name.lower().replace(' ', '-')}",
                    summary=f"Demo organization: {org_name}",
                )
            )

        module_samples = [
            ("api_key", 8, "Synthetic demo API key metadata (dev/test/prod-label/read-only)"),
            ("gateway_request", 24, "Simulated demo gateway request telemetry"),
            ("audit_log", 16, "Simulated demo governance audit event"),
            ("workflow", 5, "Demo automation workflow template"),
            ("email_outbox", 8, "Demo-only unsent email outbox example"),
            ("sandbox_invoice", 6, "Sandbox-only demo invoice ($0.00 live charge)"),
        ]
        for rtype, count, desc in module_samples:
            for i in range(count):
                session.add(
                    DemoBatchRecord(
                        demo_batch_id=batch_id,
                        record_type=rtype,
                        record_id=f"{rtype}-{batch_id}-{i + 1}",
                        summary=f"{desc} #{i + 1}",
                    )
                )

        setting.active_batch_id = batch_id
        setting.last_generated_at = now
        setting.updated_by = actor[:120]
        setting.updated_at = now
        await session.flush()

        status_data = await DemoDataService.get_status(session)
        status_data["already_exists"] = False
        return status_data

    @staticmethod
    async def list_demo_students(
        session: AsyncSession,
        search: str | None = None,
        organization: str | None = None,
        status: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        setting = await DemoDataService.get_or_create_setting(session)
        if not setting.demo_mode_enabled:
            return {"demo_mode_enabled": False, "total": 0, "items": []}

        stmt = select(DemoStudentProfile)
        if organization and organization != "all":
            stmt = stmt.where(DemoStudentProfile.organization_name == organization)
        if status and status != "all":
            stmt = stmt.where(DemoStudentProfile.account_status == status)
        if search and search.strip():
            q = f"%{search.strip()}%"
            stmt = stmt.where(
                DemoStudentProfile.full_name.ilike(q)
                | DemoStudentProfile.display_email.ilike(q)
                | DemoStudentProfile.academic_branch.ilike(q)
            )

        total = (
            await session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = (
            await session.execute(
                stmt.order_by(DemoStudentProfile.full_name.asc()).limit(limit).offset(offset)
            )
        ).scalars().all()

        return {
            "demo_mode_enabled": True,
            "total": int(total),
            "items": [
                {
                    "id": r.id,
                    "full_name": r.full_name,
                    "display_email": r.display_email,
                    "college_name": r.college_name,
                    "academic_branch": r.academic_branch,
                    "academic_year": r.academic_year,
                    "organization_name": r.organization_name,
                    "assigned_role": r.assigned_role,
                    "account_status": r.account_status,
                    "demo_batch_id": r.demo_batch_id,
                    "is_demo": r.is_demo,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
        }

    @staticmethod
    async def reset_demo_batch(
        session: AsyncSession, batch_id: str, actor: str
    ) -> dict:
        del_students = await session.execute(
            delete(DemoStudentProfile).where(DemoStudentProfile.demo_batch_id == batch_id)
        )
        del_records = await session.execute(
            delete(DemoBatchRecord).where(DemoBatchRecord.demo_batch_id == batch_id)
        )
        setting = await DemoDataService.get_or_create_setting(session)
        if setting.active_batch_id == batch_id:
            setting.active_batch_id = None
            setting.demo_mode_enabled = False
            setting.updated_by = actor[:120]
            setting.updated_at = datetime.now(timezone.utc)
        await session.flush()

        return {
            "deleted_batch_id": batch_id,
            "deleted_students": del_students.rowcount or 0,
            "deleted_related_records": del_records.rowcount or 0,
        }
