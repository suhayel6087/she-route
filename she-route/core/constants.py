"""Structural domain constants and reference options for SHE-Route (no fake business data)."""
from __future__ import annotations

EMERGENCY_CONTACTS = [
    ("National Emergency", "112"),
    ("Women Helpline", "1091"),
    ("Women in Distress", "181"),
    ("Tourist Helpline (India)", "1363"),
]

CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY"]

CURRENCY_SYMBOLS: dict[str, str] = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "AED": "AED ",
    "SGD": "S$",
    "AUD": "A$",
    "CAD": "C$",
    "JPY": "¥",
}


def currency_symbol(code: str | None) -> str:
    return CURRENCY_SYMBOLS.get((code or "INR").upper(), f"{code or 'INR'} ")


CATEGORY_GROUPS: dict[str, str] = {
    "transportation": "Transportation",
    "accommodation": "Accommodation",
    "food": "Food & Daily Expenses",
    "activity": "Activities & Attractions",
    "additional": "Additional Expenses",
}

TRANSPORT_SUBCATEGORIES = [
    "Flight",
    "Train",
    "Bus",
    "Cab",
    "Personal vehicle",
    "Local transport",
    "Other",
]

ACCOMMODATION_TYPES = [
    "Hotel",
    "Hostel",
    "Homestay",
    "Guest House",
    "Resort",
    "Serviced Apartment",
    "Other",
]

FOOD_SUBCATEGORIES = [
    "Breakfast",
    "Lunch",
    "Dinner",
    "Snacks",
    "Water",
    "Other daily expenses",
]

ACTIVITY_SUBCATEGORIES = [
    "Tourist Attraction",
    "Guided Tour / Activity",
    "Museum / Heritage",
    "Cultural Event",
    "Other activity",
]

ADDITIONAL_SUBCATEGORIES = [
    "Shopping",
    "Emergency reserve",
    "Medical expenses",
    "Miscellaneous expenses",
    "Other costs",
]

SUBCATEGORIES_BY_GROUP: dict[str, list[str]] = {
    "transportation": TRANSPORT_SUBCATEGORIES,
    "accommodation": ACCOMMODATION_TYPES,
    "food": FOOD_SUBCATEGORIES,
    "activity": ACTIVITY_SUBCATEGORIES,
    "additional": ADDITIONAL_SUBCATEGORIES,
}

PAYMENT_METHODS = [
    "UPI",
    "Credit Card",
    "Debit Card",
    "Cash",
    "Net Banking",
    "Digital Wallet",
    "Other",
]

REPORT_CATEGORIES = [
    "Poor lighting",
    "Harassment concerns",
    "Unsafe surroundings",
    "Transportation concerns",
    "Public facility problems",
    "Other safety concerns",
]

REPORT_CATEGORY_ICONS: dict[str, str] = {
    "Poor lighting": "💡",
    "Harassment concerns": "⚠️",
    "Unsafe surroundings": "🚨",
    "Transportation concerns": "🚌",
    "Public facility problems": "🏥",
    "Other safety concerns": "📝",
}

REPORT_STATUSES = [
    "Pending review",
    "Verified",
    "Rejected",
]

REPORT_STATUS_STYLE: dict[str, tuple[str, str]] = {
    "Pending review": ("🟡", "#E8A317"),
    "Verified": ("🟢", "#2E9E6B"),
    "Rejected": ("🔴", "#D64550"),
}

TRAVEL_STYLES = [
    "Solo Explorer",
    "Budget Backpacker",
    "Group / Family",
    "Business Traveler",
    "Comfort / Luxury",
]

ITINERARY_ACTIVITY_TYPES = [
    "attraction",
    "accommodation",
    "transport",
    "meal",
    "other",
]

TRANSPORT_PREFERENCES = [
    "Balanced (Cost & Time)",
    "Cheapest First",
    "Fastest First",
    "Safety & Comfort First",
    "Train / Rail Preferred",
    "Flight Preferred",
    "Bus / Road Preferred",
]

ACCOMMODATION_TIERS = [
    "Budget Friendly",
    "Mid-Range Safe Stay",
    "Comfort / Boutique",
    "Hostel / Women-Friendly Stay",
]

FOOD_PREFERENCES = [
    "Balanced Local Cuisine",
    "Pure Vegetarian",
    "Vegan Friendly",
    "Budget Street & Casual",
    "Cafe & Comfort Dining",
]

INTEREST_CATEGORIES = [
    "Heritage & Museums",
    "Nature & Parks",
    "Viewpoints & Scenic",
    "Local Markets & Shopping",
    "Food & Cafes",
    "Spiritual & Cultural",
    "Relaxation",
]

SAFE_CHECKIN_INTERVALS = [15, 30, 60, 120, 240]

DEFAULT_EMERGENCY_MESSAGE_TEMPLATE = (
    "SHE-Route Emergency Alert from {traveler_name}: I may need assistance. "
    "Last known location: {location} ({coords_url}) at {timestamp}."
)

SAFE_TRANSPORT_REQUIREMENTS = [
    "Well-lit official stations / stops",
    "Daylight departure & arrival preferred",
    "Verified cab / ride details when available",
    "Fewer late-night transfers",
    "Reserved / women-preferred seating when offered",
]

SAFE_ACCOMMODATION_REQUIREMENTS = [
    "24/7 front desk / staffed reception",
    "Well-lit entrance & surrounding streets",
    "Near public transit & medical assistance",
    "Verified property with private lockable room",
    "Lower/middle floor or elevator access",
    "Women-only / female-friendly stay option",
]

VERIFICATION_TRANSPORT_TYPES = [
    "Flight",
    "Train",
    "Bus",
    "Taxi / Cab",
    "Rental Vehicle",
    "Local Transport",
    "Other",
]

TRANSPORT_VERIFICATION_CHECKLIST: list[tuple[str, str]] = [
    ("vehicle_matches_booking", "Does the vehicle match the booking?"),
    ("registration_matches", "Does the registration number match?"),
    ("pickup_location_correct", "Is the pickup location correct?"),
    ("driver_matches_booking", "Does the driver information match the available booking information?"),
    ("shared_with_trusted_contact", "Has the journey been shared with a trusted contact?"),
]

GUARDIAN_SESSION_STATUSES = ("active", "paused", "completed", "stopped")

GUARDIAN_PING_SOURCES = (
    "manual_update",
    "session_browser_geolocation",
    "itinerary_checkpoint",
)

GUARDIAN_DEVIATION_THRESHOLD_M = 800.0
GUARDIAN_STOP_DISTANCE_M = 120.0
GUARDIAN_STOP_THRESHOLD_MINUTES = 15
LOCATION_SHARE_TTL_HOURS = [2, 6, 12, 24, 48]



