"""Create synthetic HR PDFs for local end-to-end testing.

These files are NOT real company policies. Every page carries a synthetic
test label. Run this script from the backend folder:

    ./venv/Scripts/python.exe sample_documents/generate_sample_pdfs.py
"""

from pathlib import Path

import pymupdf

OUTPUT_DIR = Path(__file__).resolve().parent
LABEL = "SYNTHETIC TEST DATA - NOT A REAL COMPANY POLICY"

DOCUMENTS = {
    "synthetic_employee_handbook.pdf": [
        [
            "Synthetic Employee Handbook",
            "",
            "This handbook is synthetic test data. It does not describe a real "
            "company.",
            "",
            "It answers common questions about leave, attendance, working "
            "hours, public holidays and remote work.",
        ],
        [
            "Annual Leave",
            "",
            "Full-time employees receive 20 days of paid annual leave in each "
            "calendar year.",
            "",
            "Leave accrues at 1.67 days per month.",
            "",
            "Employees may carry up to 5 unused leave days into the next year.",
            "",
            "Leave requests need manager approval at least 14 days in advance.",
        ],
        [
            "Attendance",
            "",
            "Core working hours are 10:00 to 16:00.",
            "",
            "Employees may start work between 07:00 and 10:00.",
            "",
            "An employee who arrives more than 30 minutes late must tell the "
            "line manager.",
            "",
            "Repeated lateness may lead to a formal review.",
        ],
        [
            "Working Hours",
            "",
            "The standard work week is 40 hours, Monday to Friday.",
            "",
            "Standard hours are 09:00 to 17:30, with a 30-minute lunch break.",
            "",
            "Overtime needs written approval from a manager.",
        ],
        [
            "Public Holidays",
            "",
            "Employees receive 10 public holidays each year.",
            "",
            "The company also gives 1 paid company day each year.",
            "",
            "Work on a public holiday is paid at double rate.",
        ],
        [
            "Remote Work",
            "",
            "After the probation period, employees may work remotely up to "
            "2 days per week.",
            "",
            "Remote work needs manager approval.",
            "",
            "On remote days, employees must be reachable from 10:00 to 16:00.",
        ],
    ],
    "synthetic_leave_policy_update.pdf": [
        [
            "Synthetic Annual Leave Policy Update",
            "",
            "Full-time employees receive 25 days of paid annual leave per "
            "year.",
            "",
            "The carry-over limit stays at 5 days.",
            "",
            "Leave requests need manager approval at least 14 days in advance.",
        ],
        [
            "Synthetic Public Holiday Statement",
            "",
            "The company provides 12 public holidays each year.",
            "",
            "This statement is part of the synthetic leave policy update.",
        ],
    ],
    "synthetic_remote_work_guidelines.pdf": [
        [
            "Synthetic Remote Work Guidelines",
            "",
            "Eligible employees may work remotely up to 3 days per week.",
            "",
            "Remote work needs manager approval.",
        ],
        [
            "Remote Work Conditions",
            "",
            "Remote days must overlap the core hours of 10:00 to 16:00.",
            "",
            "Employees must use the company VPN on remote days.",
        ],
    ],
    "synthetic_office_facilities.pdf": [
        [
            "Synthetic Office Facilities Guide",
            "",
            "The cafeteria opens at 07:30 and closes at 15:00.",
            "",
            "Parking permits are issued by the facilities desk.",
        ],
        [
            "Office Services",
            "",
            "Meeting rooms can be booked in the calendar tool.",
            "",
            "The office is closed for cleaning on the last Friday of each "
            "month.",
        ],
    ],
}


def add_page(document: pymupdf.Document, paragraphs: list[str]) -> None:
    page = document.new_page()
    y = 72.0
    for paragraph in paragraphs:
        if paragraph:
            page.insert_textbox(
                pymupdf.Rect(72, y, 523, y + 90),
                paragraph,
                fontsize=11,
                fontname="helv",
                align=0,
            )
        y += 40
    page.insert_textbox(
        pymupdf.Rect(72, 770, 523, 800),
        f"{LABEL} - page {document.page_count}",
        fontsize=8,
        fontname="helv",
        color=(0.6, 0.0, 0.0),
    )


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for filename, pages in DOCUMENTS.items():
        document = pymupdf.open()
        try:
            for paragraphs in pages:
                add_page(document, paragraphs)
            path = OUTPUT_DIR / filename
            document.save(path)
            print(f"wrote {path.name} ({document.page_count} pages)")
        finally:
            document.close()


if __name__ == "__main__":
    main()
