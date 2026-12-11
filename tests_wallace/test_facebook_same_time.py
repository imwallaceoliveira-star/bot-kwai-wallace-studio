"""Regression: automated Facebook scheduling should never fan out across the day."""
import json
import tempfile
import unittest
from pathlib import Path

from wallace_mlabs import Mlabs


class SameTimeFacebookTests(unittest.TestCase):
    def test_ten_reels_share_selected_time(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"test.mp4"
            media.write_bytes(b"test-only-media")
            profile={"id":"page-test","handle":"Facebook Test Page"}
            batches=mlabs._enqueue_auto_pipeline_batches(
                profile,"testing-only-account",[str(media)]*10,"","","test-same-time-10",
                "schedule","standard","facebook_page",10,"17:30"
            )
            self.assertEqual(len(batches),1)
            with mlabs.db() as db:
                row=db.execute("SELECT network,publish_at,daily_limit FROM batches WHERE id=?",
                               (batches[0],)).fetchone()
                times=json.loads(row["publish_at"])
                self.assertEqual(row["network"],"facebook_page")
                self.assertEqual(len(times),10)
                self.assertEqual(set(x[11:] for x in times),{"17:30"})
                self.assertEqual(len(set(x[:10] for x in times)),1)

    def test_more_than_daily_limit_keeps_one_time_each_day(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"video.mp4"
            media.write_bytes(b"test-only-media")
            profile={"id":"page-test","handle":"Facebook Test Page"}
            batch=mlabs._enqueue_auto_pipeline_batches(
                profile,"testing-only-account",[str(media)]*14,"","","test-same-time-14",
                "schedule","standard","facebook_page",10,"11:45")[0]
            with mlabs.db() as db:
                times=json.loads(db.execute("SELECT publish_at FROM batches WHERE id=?",(batch,)).fetchone()[0])
                self.assertEqual(len(times),14)
                self.assertEqual(set(t[11:] for t in times),{"11:45"})
                self.assertEqual([sum(t[:10]==day for t in times) for day in sorted(set(t[:10] for t in times))],[10,4])

    def test_invalid_time_rejected(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"video.mp4"
            media.write_bytes(b"test-only-media")
            with self.assertRaisesRegex(ValueError,"horário"):
                mlabs._enqueue_auto_pipeline_batches(
                    {"id":"p","handle":"test"},"testing-only-account",[str(media)],"","","invalid",
                    "schedule","standard","facebook_page",10,"27:88")

    def test_five_slot_instagram_auto_schedule_keeps_five_reels_per_configured_time(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"test.mp4"
            media.write_bytes(b"test-only-media")
            times=["08:30","11:15","14:00","17:45","20:30"]
            batches=mlabs._enqueue_auto_pipeline_batches(
                {"id":"ig-test","handle":"Instagram Test"},"testing-only-account",[str(media)]*25,
                "","","test-five-slots","schedule","five_slots","instagram",25,"09:00",times
            )
            self.assertEqual(len(batches),1)
            with mlabs.db() as db:
                row=db.execute("SELECT schedule_variant,daily_limit,publish_at FROM batches WHERE id=?",
                               (batches[0],)).fetchone()
                slots=json.loads(row["publish_at"])
            self.assertEqual((row["schedule_variant"],row["daily_limit"]),("five_slots",25))
            self.assertEqual(len(set(slot[:10] for slot in slots)),1)
            self.assertEqual({time:sum(slot[11:]==time for slot in slots) for time in times},{time:5 for time in times})

    def test_day_and_night_instagram_auto_schedule_keeps_five_reels_in_each_period(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"test.mp4"
            media.write_bytes(b"test-only-media")
            batch=mlabs._enqueue_auto_pipeline_batches(
                {"id":"ig-test","handle":"Instagram Test"},"testing-only-account",[str(media)]*10,
                "","","test-daynight","schedule","daynight","instagram",10,"09:00",["08:45","20:15"]
            )[0]
            with mlabs.db() as db:
                row=db.execute("SELECT schedule_variant,daily_limit,publish_at FROM batches WHERE id=?",
                               (batch,)).fetchone()
            slots=json.loads(row["publish_at"])
            self.assertEqual((row["schedule_variant"],row["daily_limit"]),("daynight",10))
            self.assertEqual({time:sum(slot[11:]==time for slot in slots) for time in ("08:45","20:15")},
                             {"08:45":5,"20:15":5})

    def test_custom_instagram_auto_schedule_uses_daily_goal_and_cycles_selected_times(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"test.mp4"
            media.write_bytes(b"test-only-media")
            times=["09:10","13:20","18:40"]
            batch=mlabs._enqueue_auto_pipeline_batches(
                {"id":"ig-test","handle":"Instagram Test"},"testing-only-account",[str(media)]*7,
                "","","test-custom","schedule","custom","instagram",7,"09:00",times
            )[0]
            with mlabs.db() as db:
                row=db.execute("SELECT schedule_variant,daily_limit,publish_at FROM batches WHERE id=?",
                               (batch,)).fetchone()
            slots=json.loads(row["publish_at"])
            self.assertEqual((row["schedule_variant"],row["daily_limit"]),("custom",7))
            self.assertEqual([slot[11:] for slot in slots],times+times+[times[0]])

    def test_immediate_auto_schedule_keeps_five_now_then_uses_selected_instagram_distribution(self):
        with tempfile.TemporaryDirectory(prefix="wallace_schedule_test_") as tmp:
            mlabs=Mlabs(tmp)
            media=Path(tmp)/"test.mp4"
            media.write_bytes(b"test-only-media")
            batches=mlabs._enqueue_auto_pipeline_batches(
                {"id":"ig-test","handle":"Instagram Test"},"testing-only-account",[str(media)]*8,
                "","","test-now-five-slots","now","five_slots","instagram",25,"09:00",
                ["09:00","11:00","14:00","17:00","20:00"]
            )
            with mlabs.db() as db:
                rows=db.execute("SELECT publish_mode,schedule_variant,daily_limit,publish_at FROM batches WHERE id IN (?,?) ORDER BY publish_mode",
                                batches).fetchall()
            # Batch IDs are random, so validate rows by their persisted mode.
            modes={row["publish_mode"]:(row["schedule_variant"],row["daily_limit"],len(json.loads(row["publish_at"]))) for row in rows}
            self.assertEqual(modes["now"],("standard",25,5))
            self.assertEqual(modes["scheduled"],("five_slots",25,3))

if __name__=="__main__":
    unittest.main()
