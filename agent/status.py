"""Exit 0 while the pilot is active, 1 once its end date has passed.
Used by the workflow loop to stop itself. Open-ended unless an end date is set
(by email to the system, or the PILOT_END repository variable)."""
import sys
from datetime import date, timedelta

from . import store
from .clock import pilot_end, today_et

end = pilot_end(store.rules())
active = not end or today_et() <= (date.fromisoformat(end) + timedelta(days=1)).isoformat()
print(f"pilot end: {end or 'open-ended'}; active: {active}")
sys.exit(0 if active else 1)
