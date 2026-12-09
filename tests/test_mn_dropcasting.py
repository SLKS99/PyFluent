import asyncio
from collections import Counter
import unittest

from pyfluent.agent_controller import AgenticFluentController
from pyfluent.mn_dropcasting import MnDropcastingConfig, execute_plan, validate_plan


class FakeBackend:
    def __init__(self, simulation_mode=True):
        self.calls = []

    async def setup(self):
        pass

    async def run_method(self, method_name):
        pass

    async def wait_for_channel(self, timeout):
        return True

    async def stop(self):
        pass

    def __getattr__(self, name):
        def command(*args, **kwargs):
            self.calls.append((name, kwargs))
        return command


class MnDropcastingTests(unittest.TestCase):
    def test_mn_plan_and_direct_execution_counts(self):
        config = MnDropcastingConfig()
        plan = validate_plan(config)
        self.assertTrue(plan["valid"])
        self.assertEqual(plan["well_count"], 96)
        self.assertEqual(
            plan["source_totals_ul_excluding_dead_volume"]["host:A1"], 1039.5
        )
        self.assertEqual(
            plan["source_totals_ul_excluding_dead_volume"]["mn:B2"], 160.5
        )

        backends = []

        def factory(**kwargs):
            backend = FakeBackend(**kwargs)
            backends.append(backend)
            return backend

        async def scenario():
            controller = AgenticFluentController(factory)
            await controller.connect()
            await controller.open_api_channel(config.method_name)
            return await execute_plan(controller, config)

        result = asyncio.run(scenario())

        counts = Counter(name for name, _ in backends[0].calls)
        self.assertTrue(result["ok"])
        self.assertEqual(counts["get_tips"], 20)
        self.assertEqual(counts["drop_tips_to_location"], 20)
        self.assertEqual(counts["aspirate_volume"], 224)
        self.assertEqual(counts["dispense_volume"], 224)
        self.assertEqual(counts["fca_move_to_safe_position"], 1)


if __name__ == "__main__":
    unittest.main()
