"""
Seeds the database with synthetic (non-real) demo data:
departments, doctors, appointment slots, and two demo accounts
(one patient, one staff member).

Run with: python seed.py
"""
from datetime import datetime, timedelta

from app.database import SessionLocal, init_db
from app.models import Department, Doctor, AppointmentSlot, SlotStatus, User, Role, PatientProfile
from app.auth import hash_password

DEPARTMENTS = [
    ("Cardiology", "Heart and cardiovascular care"),
    ("Orthopedics", "Bones, joints, and musculoskeletal care"),
    ("General Medicine", "General adult primary care"),
    ("Pediatrics", "Care for infants, children, and adolescents"),
    ("Dermatology", "Skin, hair, and nail care"),
]

DOCTORS = {
    "Cardiology": ["Dr. Asha Rao", "Dr. Miguel Torres"],
    "Orthopedics": ["Dr. Ken Walsh"],
    "General Medicine": ["Dr. Priya Nair", "Dr. Sam O'Brien"],
    "Pediatrics": ["Dr. Lena Kim"],
    "Dermatology": ["Dr. Omar Haddad"],
}


def seed():
    init_db()
    db = SessionLocal()
    try:
        if db.query(Department).count() > 0:
            print("Database already seeded - skipping.")
            return

        dept_objs = {}
        for name, desc in DEPARTMENTS:
            dept = Department(name=name, description=desc, active=True)
            db.add(dept)
            db.flush()
            dept_objs[name] = dept

        for dept_name, doctor_names in DOCTORS.items():
            dept = dept_objs[dept_name]
            for doc_name in doctor_names:
                doctor = Doctor(department_id=dept.id, name=doc_name, active=True)
                db.add(doctor)
                db.flush()
                # Create open slots across the next 10 business days.
                for day_offset in range(1, 11):
                    day = datetime.utcnow().replace(minute=0, second=0, microsecond=0) + timedelta(days=day_offset)
                    for hour in (9, 11, 14):
                        start = day.replace(hour=hour)
                        end = start + timedelta(minutes=30)
                        db.add(AppointmentSlot(doctor_id=doctor.id, start_time=start, end_time=end,
                                                status=SlotStatus.open))

        # Demo accounts (synthetic, not real patients/staff).
        patient_user = User(name="Jordan Patient", email="patient@example.com",
                             password_hash=hash_password("Patient123!"), role=Role.patient)
        staff_user = User(name="Riley Staff", email="staff@example.com",
                           password_hash=hash_password("Staff123!"), role=Role.staff)
        db.add_all([patient_user, staff_user])
        db.flush()

        db.add(PatientProfile(user_id=patient_user.id, date_of_birth="1990-05-14", phone="555-0100",
                               preferred_language="en", emergency_contact="555-0199 (spouse)"))

        db.commit()
        print("Seed complete.")
        print("Demo patient login: patient@example.com / Patient123!")
        print("Demo staff login:   staff@example.com / Staff123!")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
