"""Fake-value pools.

Kept as plain data rather than a Faker dependency for two reasons: the
selection must be a pure function of the HMAC digest (Faker's seeding is global
and process-stateful, which breaks reproducibility under parallelism), and
vendoring ~200 strings is cheaper than a transitive dependency tree in a tool
that will be run inside a compliance boundary.

Pools are deliberately multi-cultural: a redacted Indian prospectus that
suddenly contains only Anglo-American names is visibly synthetic, which
undermines the point of realistic pseudonyms.
"""

from __future__ import annotations

GIVEN_NAMES: tuple[str, ...] = (
    "John", "Jane", "Peter", "Mary", "Arjun", "Priya", "Rahul", "Anita",
    "Vikram", "Neha", "Sanjay", "Kavita", "Rohan", "Deepa", "Aditya", "Meera",
    "Karan", "Sunita", "Nikhil", "Pooja", "Raj", "Shalini", "Amit", "Divya",
    "Suresh", "Anjali", "Manish", "Ritu", "Vivek", "Swati", "Gaurav", "Nisha",
    "Alan", "Clara", "David", "Emma", "Frank", "Grace", "Henry", "Iris",
    "James", "Karen", "Louis", "Nina", "Oscar", "Paula", "Quentin", "Rita",
    "Samuel", "Tara", "Victor", "Wendy", "Xavier", "Yasmin", "Zara", "Miguel",
    "Sofia", "Omar", "Leila", "Chen", "Mei", "Kenji", "Yuki", "Ade", "Nadia",
)

FAMILY_NAMES: tuple[str, ...] = (
    "Doe", "Parker", "Smith", "Jones", "Sharma", "Verma", "Nair", "Iyer",
    "Reddy", "Kulkarni", "Deshmukh", "Rao", "Bose", "Chatterjee", "Menon",
    "Pillai", "Kapoor", "Malhotra", "Bhatt", "Chauhan", "Sethi", "Ahuja",
    "Fernandes", "Dsouza", "Pinto", "Lobo", "Anderson", "Baker", "Carter",
    "Dixon", "Evans", "Foster", "Gray", "Hughes", "Ingram", "Jenkins",
    "Keller", "Lambert", "Morgan", "Norton", "Oliver", "Preston", "Quinn",
    "Reeves", "Sinclair", "Turner", "Underwood", "Vaughn", "Walsh", "Yates",
    "Zimmer", "Okafor", "Mensah", "Haddad", "Rashid", "Tanaka", "Watanabe",
    "Silva", "Costa", "Moreau", "Dubois", "Novak", "Petrov", "Larsen",
)

COMPANY_HEADS: tuple[str, ...] = (
    "Northwind", "Contoso", "Fabrikam", "Adventure Works", "Blue Yonder",
    "Litware", "Proseware", "Wingtip", "Tailspin", "Woodgrove", "Alpine",
    "Cascade", "Meridian", "Summit Ridge", "Ironwood", "Silverbrook",
    "Greenfield", "Harbourline", "Kingsbridge", "Lakeshore", "Maplewood",
    "Northgate", "Oakhaven", "Pinecrest", "Quarryside", "Riverbend",
    "Stonegate", "Thornhill", "Umbercrest", "Vantage Point", "Westmoor",
    "Yellowstone", "Zephyr", "Aurora Field", "Brightwater", "Clearpoint",
)

COMPANY_TAILS: tuple[str, ...] = (
    "Limited", "Private Limited", "Holdings", "Industries", "Ventures",
    "Enterprises", "Technologies", "Solutions", "Partners", "Group",
)

STREET_NAMES: tuple[str, ...] = (
    "Maple", "Cedar", "Willow", "Ashwood", "Birchgrove", "Elmfield",
    "Foxglove", "Hazelmere", "Juniper", "Larkspur", "Marigold", "Nightingale",
    "Primrose", "Rosewood", "Sycamore", "Thistle", "Verbena", "Wisteria",
)

STREET_TYPES: tuple[str, ...] = (
    "Road", "Marg", "Street", "Avenue", "Lane", "Crescent", "Boulevard", "Path",
)

CITIES: tuple[str, ...] = (
    "Ashford", "Brenton", "Calderfield", "Denbury", "Eastvale", "Fairmont",
    "Glenmore", "Hartwell", "Inverleigh", "Kirkstone", "Lynhaven", "Merrow",
)

STATES: tuple[str, ...] = (
    "Eastshire", "Westmarch", "Northvale", "Southridge", "Midcounty",
)
