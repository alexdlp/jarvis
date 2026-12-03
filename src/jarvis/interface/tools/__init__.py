# Import UI-enabled modules so their decorators register tools with Apps.
from jarvis.interface.tools import capture as _capture
from jarvis.interface.tools.google_calendar import connect_google_calendar
from jarvis.interface.tools.health import hello
from jarvis.interface.tools.query import query_workitems
from jarvis.interface.tools.update import update_workitem

TOOLS = [
    hello,
    connect_google_calendar,
    query_workitems,
    update_workitem,
]

__all__ = ["TOOLS"]
