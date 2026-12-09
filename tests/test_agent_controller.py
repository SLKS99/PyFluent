import asyncio
import unittest

from pyfluent.agent_controller import AgenticFluentController


class FakeBackend:
    def __init__(self, simulation_mode=True):
        self.simulation_mode = simulation_mode
        self.calls = []

    async def setup(self):
        self.calls.append(("setup", {}))

    async def run_method(self, method_name):
        self.calls.append(("run_method", {"method_name": method_name}))

    async def wait_for_channel(self, timeout):
        self.calls.append(("wait_for_channel", {"timeout": timeout}))
        return True

    async def stop(self):
        self.calls.append(("stop", {}))

    def __getattr__(self, name):
        def command(*args, **kwargs):
            self.calls.append((name, kwargs))
        return command


async def ready_controller():
    instances = []

    def factory(**kwargs):
        backend = FakeBackend(**kwargs)
        instances.append(backend)
        return backend

    controller = AgenticFluentController(factory)
    await controller.connect(simulation_mode=True)
    await controller.open_api_channel("Test API")
    return controller, instances[0]


class AgentControllerTests(unittest.TestCase):
    def test_direct_pipetting_converts_wells_and_records_command(self):
        async def scenario():
            controller, backend = await ready_controller()
            await controller.aspirate([10, 20], "Plate", ["A1", "B1"], [0, 1])
            return controller, backend

        controller, backend = asyncio.run(scenario())
        call = next(item for item in backend.calls if item[0] == "aspirate_volume")
        self.assertEqual(call[1]["volumes"], [10.0, 20.0])
        self.assertEqual(call[1]["well_offsets"], [0, 1])
        self.assertEqual(controller.status()["last_command"], "aspirate")

    def test_rejects_mismatched_vectors_and_bad_wells(self):
        async def scenario():
            controller, _ = await ready_controller()
            with self.assertRaisesRegex(ValueError, "equal lengths"):
                await controller.dispense([10], "Plate", ["A1", "B1"], [0])
            with self.assertRaisesRegex(ValueError, "Invalid 96-well position"):
                await controller.aspirate([10], "Plate", ["A13"], [0])

        asyncio.run(scenario())

    def test_physical_connection_requires_interlock(self):
        controller = AgenticFluentController(FakeBackend)
        with self.assertRaisesRegex(PermissionError, "Arm hardware"):
            asyncio.run(controller.connect(simulation_mode=False))


if __name__ == "__main__":
    unittest.main()
