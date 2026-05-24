from . import sap, utility, travel

# Map a source system value -> its parse(file_bytes) -> iterable[SourceRow] fn.
PARSERS = {
    "sap": sap.parse,
    "utility": utility.parse,
    "travel": travel.parse,
}
