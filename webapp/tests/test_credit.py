"""Tests for the credit that autofill gives people for the periods they weren't at camp for.

Run from the repo root, with the same settings as the app: .venv/bin/python -m unittest discover webapp/tests
It reads the function out of its module, because importing the app's modules connects to the database and sets it up.
"""
import ast
import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

SOURCE = os.path.join(os.path.dirname(__file__), '..', 'app', 'tablefunctions.py')
with open(SOURCE, encoding='utf-8') as f:
    found = [n for n in ast.parse(f.read()).body if isinstance(n, ast.FunctionDef) and n.name == 'missedcredits']
namespace = {}
exec(compile(ast.Module(found, []), SOURCE, 'exec'), namespace)
missedcredits = namespace['missedcredits']

START = datetime(2027, 1, 1, 9)
#six periods, numbered from 0, that each start on the hour and take 45 minutes
PERIODS = [SimpleNamespace(periodid=n, starttime=START + timedelta(hours=n), endtime=START + timedelta(hours=n, minutes=45)) for n in range(6)]


def stay(first=0, last=5):
    return PERIODS[first].starttime, PERIODS[last].endtime


class MissedCredits(unittest.TestCase):
    def credits(self, stays, plays, absences=(), peers=None, levels=None):
        plays = {(u, n) for u, periods in plays.items() for n in periods}
        levels = {u: (levels or {}).get(u, 3) for u in stays}
        return missedcredits(list(stays), list(stays) if peers is None else peers, PERIODS, stays, levels, plays, set(absences))

    def test_full_stay_gets_nothing(self):
        self.assertEqual(self.credits({'a': stay(), 'b': stay()}, {'a': [0, 1, 2]}), {'a': 0, 'b': 0})

    def test_late_arrival_gets_the_average(self):
        #a and b play 3 and 1 times before late arrives. What happens afterwards doesn't count
        credits = self.credits({'a': stay(), 'b': stay(), 'late': stay(3)}, {'a': [0, 1, 2, 4], 'b': [0, 5]})
        self.assertEqual(credits, {'a': 0, 'b': 0, 'late': 2})

    def test_period_in_progress_on_arrival_is_missed(self):
        late = (PERIODS[1].starttime + timedelta(minutes=1), PERIODS[5].endtime)
        self.assertEqual(self.credits({'a': stay(), 'late': late}, {'a': [0, 1, 2]})['late'], 2)

    def test_early_leaver(self):
        self.assertEqual(self.credits({'a': stay(), 'early': stay(0, 3)}, {'a': [3, 4, 5]})['early'], 2)

    def test_absent_peers_are_left_out_of_the_average(self):
        credits = self.credits({'a': stay(), 'b': stay(), 'late': stay(1)}, {'a': [0]}, absences=[('b', 0)])
        self.assertEqual(credits['late'], 1)

    def test_own_absence_is_not_credited(self):
        self.assertEqual(self.credits({'a': stay(), 'b': stay()}, {'a': [0, 1]}, absences=[('b', 0), ('b', 1)])['b'], 0)

    def test_nobody_to_compare_with(self):
        self.assertEqual(self.credits({'late': stay(2)}, {}), {'late': 0})
        self.assertEqual(self.credits({'late': stay(2), 'other': stay()}, {'other': [0]}, peers=[])['late'], 0)

    def test_two_late_arrivals(self):
        #second is compared with first as well, once first is there: a's whole play, then half of a's and half of first's
        credits = self.credits({'a': stay(), 'first': stay(1), 'second': stay(3)}, {'a': [0, 1], 'first': [2]})
        self.assertEqual(credits, {'a': 0, 'first': 1, 'second': 2})

    def test_a_play_outside_their_stay_is_not_counted_twice(self):
        self.assertEqual(self.credits({'a': stay(), 'late': stay(2)}, {'a': [0, 1], 'late': [0]})['late'], 1)

    def test_compared_with_their_own_level(self):
        stays = {'three': stay(), 'five': stay(), 'latethree': stay(3), 'latefive': stay(3)}
        credits = self.credits(stays, {'three': [0, 1, 2], 'five': [0]}, levels={'five': 5, 'latefive': 5})
        self.assertEqual(credits, {'three': 0, 'five': 0, 'latethree': 3, 'latefive': 1})

    def test_compared_with_any_level_if_nobody_of_theirs_was_available(self):
        stays = {'a': stay(), 'b': stay(), 'five': stay(1), 'latefive': stay(3)}
        #nobody else of level 5 is there in period 0, and in period 2 the only one is absent
        credits = self.credits(stays, {'a': [0, 1, 2], 'b': [2]}, absences=[('five', 2)], levels={'five': 5, 'latefive': 5})
        self.assertEqual(credits['latefive'], 0.5 + 0 + 1)

    def test_no_dates(self):
        self.assertEqual(self.credits({'a': stay(), 'b': (None, None)}, {'a': [0]}), {'a': 0, 'b': 1})


if __name__ == '__main__':
    unittest.main()
