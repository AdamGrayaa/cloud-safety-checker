import unittest

from checker.demo import demo_prices
from checker.prices import Prices


def disk(size, sku="StandardSSD_LRS"):
    return {"location": "francecentral", "sku": {"name": sku}, "properties": {"diskSizeGB": size}}


class PriceList(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.prices = Prices("EUR", lambda text: self.asked.append(text) or demo_prices(text))

    def test_disks_are_billed_as_the_next_size_up(self):
        self.assertEqual(self.prices.disk(disk(3)), 0.3008)
        self.assertEqual(self.prices.disk(disk(65)), 9.6258)
        self.assertEqual(self.prices.disk(disk(128)), 9.6258)
        for size, sku, meter in ((4, "Standard_LRS", "S4 LRS"), (129, "Premium_LRS", "P15 LRS"), (32767, "StandardSSD_ZRS", "E80 ZRS")):
            self.prices.disk(disk(size, sku))
            self.assertIn("meterName eq '%s Disk'" % meter, self.asked[-1])

    def test_kinds_without_a_simple_price_have_none(self):
        self.assertIsNone(self.prices.disk(disk(100, "PremiumV2_LRS")))
        self.assertIsNone(self.prices.disk(disk(None)))
        self.assertIsNone(self.prices.disk(disk(99999)))

    def test_windows_and_linux_have_their_own_price(self):
        def machine(system):
            return {"location": "France Central", "properties": {
                "hardwareProfile": {"vmSize": "Standard_B1s"}, "storageProfile": {"osDisk": {"osType": system}}}}
        self.assertAlmostEqual(self.prices.vm(machine("Linux")), 0.0108 * 730)
        self.assertAlmostEqual(self.prices.vm(machine("Windows")), 0.0144 * 730)

    def test_app_plan_counts_its_copies(self):
        plan = {"location": "francecentral", "kind": "linux", "sku": {"name": "B1", "capacity": 2}}
        self.assertAlmostEqual(self.prices.app_plan(plan), 2 * 0.0164 * 730)
        self.prices.app_plan({"location": "x", "sku": {"name": "P1v3"}})
        self.assertIn("skuName eq 'P1 v3'", self.asked[-1])

    def test_each_question_is_asked_once(self):
        self.prices.disk(disk(4))
        self.prices.disk(disk(4))
        self.assertEqual(len(self.asked), 1)

    def test_no_guess_when_several_prices_fit(self):
        row = {"retailPrice": 1.0, "unitOfMeasure": "1/Month", "tierMinimumUnits": 0}
        self.assertIsNone(Prices("EUR", lambda text: [row, dict(row, retailPrice=2.0)]).disk(disk(4)))

    def test_a_silent_price_list_does_not_stop_the_scan(self):
        def broken(text):
            raise OSError("no internet")
        prices = Prices("EUR", broken)
        self.assertIsNone(prices.disk(disk(4)))
        self.assertTrue(prices.failed)

    def test_nothing_private_is_sent(self):
        self.prices.disk(dict(disk(4), id="/subscriptions/secret", name="my-private-disk"))
        self.assertNotIn("secret", self.asked[0])
        self.assertNotIn("private", self.asked[0])
