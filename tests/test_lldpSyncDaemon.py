import os
import sys
# noinspection PyUnresolvedReferences
import tests.mock_tables.dbconnector
import time


modules_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(modules_path, 'src'))

from unittest import TestCase
import json
import mock
import re
import lldp_syncd
import lldp_syncd.conventions
import lldp_syncd.daemon
from swsscommon.swsscommon import SonicV2Connector

INPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'subproc_outputs')
TABLE_PREFIX = "LLDP_ENTRY_TABLE:"

def create_dbconnector():
    db = SonicV2Connector()
    db.connect(db.APPL_DB)
    return db


def make_seconds(days, hours, minutes, seconds):
    """
    >>> make_seconds(0,5,9,5)
    18545
    """
    return seconds + (60 * minutes) + (60 * 60 * hours) + (24 * 60 * 60 * days)


class TestLldpSyncDaemon(TestCase):
    def setUp(self):
        with open(os.path.join(INPUT_DIR, 'lldpctl.json')) as f:
            self._json = json.load(f)

        with open(os.path.join(INPUT_DIR, 'lldpctl_mgmt_only.json')) as f:
            self._json_short = json.load(f)

        with open(os.path.join(INPUT_DIR, 'short_short.json')) as f:
            self._json_short_short = json.load(f)

        with open(os.path.join(INPUT_DIR, 'lldpctl_single_loc_mgmt_ip.json')) as f:
            self._single_loc_mgmt_ip = json.load(f)

        with open(os.path.join(INPUT_DIR, 'interface_only.json')) as f:
            self._interface_only = json.load(f)

        with open(os.path.join(INPUT_DIR, 'lldpctl_no_neighbors_loc_mgmt_ip.json')) as f:
            self._no_neighbors_loc_mgmt_ip = json.load(f)

        self.daemon = lldp_syncd.LldpSyncDaemon()

    def test_appl_db_uses_unix_socket(self):
        self.assertIs(self.daemon.db_connector.use_unix_socket_path, True)
        self.assertIs(self.daemon.db_connector.authenticate, True)
        self.assertEqual(
            self.daemon.db_connector.connected_dbs,
            [self.daemon.db_connector.APPL_DB]
        )

    def test_parse_json(self):
        jo = self.daemon.parse_update(self._json)
        print(json.dumps(jo, indent=3))

    def test_parse_short(self):
        jo = self.daemon.parse_update(self._json_short)
        print(json.dumps(jo, indent=3))

    def test_parse_short_short(self):
        jo = self.daemon.parse_update(self._json_short_short)
        print(json.dumps(jo, indent=3))

    def test_sync_roundtrip(self):
        parsed_update = self.daemon.parse_update(self._json)
        self.daemon.sync(parsed_update)
        db = create_dbconnector()
        keys = db.keys(db.APPL_DB)

        dump = {}
        for k in keys:
            # The test case is for LLDP neighbor information.
            # Need to filter LLDP_LOC_CHASSIS entry because the entry is removed from parsed_update after executing daemon.sync().
            if k != 'LLDP_LOC_CHASSIS':
                dump[k] = db.get_all(db.APPL_DB, k)
        print(json.dumps(dump, indent=3))

        # convert dict keys to ints for easy comparison
        jo = {'LLDP_ENTRY_TABLE:'+ k: v for k, v in parsed_update.items()}
        self.assertEqual(jo, dump)

        # test enumerations
        for k, v in dump.items():
            chassis_subtype = v['lldp_rem_chassis_id_subtype']
            chassis_id = v['lldp_rem_chassis_id']
            if int(chassis_subtype) == lldp_syncd.conventions.LldpChassisIdSubtype.macAddress:
                if re.match(r'^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$', chassis_id) is None:
                    self.fail("Non-mac returned for chassis ID")
            else:
                self.fail("Test data only contains chassis MACs")

    def test_timeparse(self):
        self.assertEqual(lldp_syncd.daemon.parse_time("0 day, 05:09:02"), make_seconds(0, 5, 9, 2))
        self.assertEqual(lldp_syncd.daemon.parse_time("2 days, 05:59:02"), make_seconds(2, 5, 59, 2))
        self.assertEqual(lldp_syncd.daemon.parse_time("-2 days, -23:-55:-02"), make_seconds(0, 0, 0, 0))

    def parse_mgmt_ip(self, json_file):
        parsed_update = self.daemon.parse_update(json_file)
        mgmt_ip_str = parsed_update['local-chassis'].get('lldp_loc_man_addr')
        json_chassis = json.dumps(json_file['lldp_loc_chassis']['local-chassis']['chassis'])
        chassis_dict = json.loads(json_chassis)
        json_mgmt_ip = list(chassis_dict.values())[0]['mgmt-ip']
        if isinstance(json_mgmt_ip, list):
            i=0
            for mgmt_ip in mgmt_ip_str.split(','):
                self.assertEqual(mgmt_ip, json_mgmt_ip[i])
                i+=1
        else:
            self.assertEqual(mgmt_ip_str, json_mgmt_ip)

    def test_multiple_mgmt_ip(self):
        self.parse_mgmt_ip(self._json)

    def test_single_mgmt_ip(self):
        self.parse_mgmt_ip(self._single_loc_mgmt_ip)

    def test_local_mgmt_ip_no_neighbors(self):
        self.parse_mgmt_ip(self._no_neighbors_loc_mgmt_ip)

    def test_loc_chassis(self):
        parsed_update = self.daemon.parse_update(self._json)
        parsed_loc_chassis = parsed_update['local-chassis']
        self.daemon.sync(parsed_update)
        db = create_dbconnector()
        db_loc_chassis_data = db.get_all(db.APPL_DB, 'LLDP_LOC_CHASSIS')
        self.assertEqual(parsed_loc_chassis, db_loc_chassis_data)

    def test_remote_sys_capability_list(self):
        interface_list = self._interface_only['lldp'].get('interface')
        for interface in interface_list:
            (if_name, if_attributes), = interface.items()
            capability_list = self.daemon.get_sys_capability_list(if_attributes, if_name, "fake_chassis_id")
            self.assertNotEqual(capability_list, [])

    def test_changed_deleted_interface(self):
        parsed_update = self.daemon.parse_update(self._json)
        self.daemon.sync(parsed_update)
        db = create_dbconnector()
        keys = db.keys(db.APPL_DB)
        # Check if each lldp_rem_time_mark is changed
        dump = {}
        for k in keys:
            if k != 'LLDP_LOC_CHASSIS':
                if 'eth0' in k or 'Ethernet0' in k:
                    dump[k] = db.get(db.APPL_DB, k, 'lldp_rem_time_mark')
                elif 'Ethernet100' in k:
                    dump[k] = db.get(db.APPL_DB, k, 'lldp_rem_port_desc')

        time.sleep(1)
        # simulate lldp_rem_time_mark was changed or port description was changed or interface was removed
        changed_json = self._json.copy()
        changed_json['lldp']['interface'][0]['eth0']['age'] = '0 day, 05:09:12'
        changed_json['lldp']['interface'][1]['Ethernet0']['age'] = '0 day, 05:09:15'
        changed_json['lldp']['interface'][2]['Ethernet100']['port']['descr'] = "I'm a little teapot, too."
        changed_json['lldp']['interface'].pop(3) # Remove interface Ethernet104

        parsed_update = self.daemon.parse_update(changed_json)
        self.daemon.sync(parsed_update)
        keys = db.keys(db.APPL_DB)

        jo = {}
        for k in keys:
            if k != 'LLDP_LOC_CHASSIS':
                if 'eth0' in k or 'Ethernet0' in k:
                    jo[k] = db.get(db.APPL_DB, k, 'lldp_rem_time_mark')
                    self.assertEqual(int(jo[k]), int(dump[k])+10)
                elif 'Ethernet100' in k:
                    jo[k] = db.get(db.APPL_DB, k, 'lldp_rem_port_desc')
                    self.assertEqual(dump[k], "")
                    self.assertEqual(jo[k], "I'm a little teapot, too.")
                else:
                    jo[k] = db.get_all(db.APPL_DB, k)
        if 'LLDP_ENTRY_TABLE:Ethernet104' in jo:
            self.fail("After removing Ethernet104, it is still found in APPL_DB!")

    @mock.patch('subprocess.check_output')
    def test_invalid_chassis_name(self, mock_check_output):
        # mock the invalid chassis name
        mock_check_output.return_value = '''
        {
            "local-chassis": {
                "chassis": {
                    "chassis_name\1": {
                        "id": {
                        "type": "mac",
                        "value": "aa:bb:cc:dd:ee:ff"
                        },
                        "descr": "SONiC Software Version: SONiC.20230531.22",
                        "capability": [
                            {
                                "type": "Bridge",
                                "enabled": true
                            },
                            {
                                "type": "Router",
                                "enabled": true
                            },
                            {
                                "type": "Wlan",
                                "enabled": false
                            },
                            {
                                "type": "Station",
                                "enabled": false
                            }
                        ]
                    }
                }
            }
        }
        '''
        result = self.daemon.source_update()
        self.assertIsNone(result)


    def test_changed_interface(self):
        parsed_update = self.daemon.parse_update(self._json)
        self.daemon.sync(parsed_update)
        db = create_dbconnector()
        keys = db.keys(db.APPL_DB)
        # Check if each lldp_rem_time_mark is changed
        dump = {}
        for k in keys:
            if k != 'LLDP_LOC_CHASSIS':
                if TABLE_PREFIX + 'eth0' == k or TABLE_PREFIX + 'Ethernet0' == k:
                    dump[k] = db.get(db.APPL_DB, k, 'lldp_rem_time_mark')

        time.sleep(1)
        # simulate lldp_rem_time_mark was changed or port description was changed or interface was removed
        changed_json = self._json.copy()
        changed_json['lldp']['interface'][0]['eth0']['age'] = '0 day, 05:09:12'
        changed_json['lldp']['interface'][1]['Ethernet0']['age'] = '0 day, 05:09:15'

        parsed_update = self.daemon.parse_update(changed_json)
        self.daemon.sync(parsed_update)
        keys = db.keys(db.APPL_DB)

        jo = {}
        for k in keys:
            if k != 'LLDP_LOC_CHASSIS':
                if TABLE_PREFIX + 'eth0' == k or TABLE_PREFIX + 'Ethernet0' == k:
                    jo[k] = db.get(db.APPL_DB, k, 'lldp_rem_time_mark')
                    self.assertEqual(int(jo[k]), int(dump[k])+10)
                else:
                    jo[k] = db.get_all(db.APPL_DB, k)
        time.sleep(1)
        # simulate lldp_rem_time_mark was changed or port description was changed or interface was removed
        changed_json = self._json.copy()
        changed_json['lldp']['interface'][0]['eth0']['age'] = '0 day, 05:09:12'
        changed_json['lldp']['interface'][1]['Ethernet0']['port']['descr'] = 'Ethernet1'

        parsed_update = self.daemon.parse_update(changed_json)
        self.daemon.sync(parsed_update)
        keys = db.keys(db.APPL_DB)

        jo = {}
        for k in keys:
            if k != 'LLDP_LOC_CHASSIS':
                if TABLE_PREFIX + 'eth0' == k:
                    jo[k] = db.get(db.APPL_DB, k, 'lldp_rem_time_mark')
                    self.assertEqual(int(jo[k]), int(dump[k])+10)
                elif TABLE_PREFIX + 'Ethernet0' == k:
                    jo[k] = db.get(db.APPL_DB, k, 'lldp_rem_port_desc')
                    self.assertEqual(jo[k], 'Ethernet1')
                else:
                    jo[k] = db.get_all(db.APPL_DB, k)

    def test_chassis_cache_no_db_calls_when_unchanged(self):
        """
        Test that database operations are not called when chassis data hasn't changed.
        """
        # First sync to populate chassis_cache
        parsed_update = self.daemon.parse_update(self._json)
        self.daemon.sync(parsed_update)
        initial_cache = self.daemon.chassis_cache.copy()

        # Sync again with same data - DB operations should NOT be called
        parsed_update_same = self.daemon.parse_update(self._json)

        with mock.patch.object(self.daemon.db_connector, 'delete') as mock_delete, \
             mock.patch.object(self.daemon.db_connector, 'set') as mock_set:

            self.daemon.sync(parsed_update_same)

            # Verify chassis DB operations were NOT called
            chassis_deletes = [c for c in mock_delete.call_args_list
                             if len(c[0]) > 1 and c[0][1] == 'LLDP_LOC_CHASSIS']
            chassis_sets = [c for c in mock_set.call_args_list
                          if len(c[0]) > 1 and c[0][1] == 'LLDP_LOC_CHASSIS']

            self.assertEqual(len(chassis_deletes), 0)
            self.assertEqual(len(chassis_sets), 0)
            self.assertEqual(self.daemon.chassis_cache, initial_cache)

    def test_chassis_cache_repopulates_missing_db_entry(self):
        """
        Test that unchanged chassis data is rewritten when its DB entry is missing.
        """
        parsed_update = self.daemon.parse_update(self._json)
        self.daemon.sync(parsed_update)
        initial_cache = self.daemon.chassis_cache.copy()

        self.daemon.db_connector.delete(
            self.daemon.db_connector.APPL_DB,
            self.daemon.LLDP_LOC_CHASSIS_TABLE
        )
        parsed_update_same = self.daemon.parse_update(self._json)

        with mock.patch.object(self.daemon.db_connector, 'delete') as mock_delete, \
             mock.patch.object(self.daemon.db_connector, 'set') as mock_set:

            self.daemon.sync(parsed_update_same)

            chassis_deletes = [c for c in mock_delete.call_args_list
                               if len(c[0]) > 1 and c[0][1] == 'LLDP_LOC_CHASSIS']
            chassis_sets = [c for c in mock_set.call_args_list
                            if len(c[0]) > 1 and c[0][1] == 'LLDP_LOC_CHASSIS']
            written_chassis = {c[0][2]: c[0][3] for c in chassis_sets}

            self.assertEqual(len(chassis_deletes), 0)
            self.assertEqual(written_chassis, initial_cache)
            self.assertEqual(self.daemon.chassis_cache, initial_cache)

    def test_interface_repopulates_missing_db_entry_when_only_time_mark_changes(self):
        """
        Test that a flushed LLDP_ENTRY_TABLE key is fully repopulated via hmset
        even when only lldp_rem_time_mark changed against the in-memory cache.
        """
        mgmt_doc = json.loads(json.dumps(self._json_short))
        parsed_initial = self.daemon.parse_update(mgmt_doc)
        self.daemon.sync(parsed_initial)

        table_key = TABLE_PREFIX + 'eth0'
        self.daemon.db_connector.delete(self.daemon.db_connector.APPL_DB, table_key)
        self.assertFalse(self.daemon.db_connector.exists(self.daemon.db_connector.APPL_DB, table_key))

        mgmt_doc_next = json.loads(json.dumps(self._json_short))
        mgmt_doc_next['lldp']['interface']['eth0']['age'] = '0 day, 20:51:55'
        parsed_next = self.daemon.parse_update(mgmt_doc_next)
        expected_eth0 = parsed_next['eth0'].copy()

        self.daemon.sync(parsed_next)

        self.assertEqual(
            self.daemon.db_connector.get_all(self.daemon.db_connector.APPL_DB, table_key),
            expected_eth0
        )

    def test_interface_restores_partial_db_entry_when_only_time_mark_changes(self):
        """
        Test that an entry holding only lldp_rem_time_mark gets its other fields back
        on the next sync.
        """
        self.daemon.sync(self.daemon.parse_update(json.loads(json.dumps(self._json_short))))

        db = self.daemon.db_connector
        table_key = TABLE_PREFIX + 'eth0'
        db.delete(db.APPL_DB, table_key)
        db.set(db.APPL_DB, table_key, 'lldp_rem_time_mark', '1')

        mgmt_doc_next = json.loads(json.dumps(self._json_short))
        mgmt_doc_next['lldp']['interface']['eth0']['age'] = '0 day, 20:51:55'
        parsed_next = self.daemon.parse_update(mgmt_doc_next)
        expected_eth0 = parsed_next['eth0'].copy()

        self.daemon.sync(parsed_next)

        self.assertEqual(db.get_all(db.APPL_DB, table_key), expected_eth0)

    def test_changed_and_deleted_interfaces_after_flush(self):
        """Repopulate changed neighbors and forget removed ones without probing before DEL."""
        db = self.daemon.db_connector
        self.daemon.sync({'eth0': {'lldp_rem_port_desc': 'old'}, 'Ethernet0': {'lldp_rem_port_desc': 'gone'}})
        for interface in ('eth0', 'Ethernet0'):
            db.delete(db.APPL_DB, TABLE_PREFIX + interface)

        updated = {'lldp_rem_port_desc': 'new'}
        with mock.patch.object(db, 'exists', wraps=db.exists) as exists:
            self.daemon.sync({'eth0': updated})
            exists.assert_not_called()

        self.assertEqual(db.get_all(db.APPL_DB, TABLE_PREFIX + 'eth0'), updated)
        self.assertFalse(db.exists(db.APPL_DB, TABLE_PREFIX + 'Ethernet0'))
        self.assertNotIn('Ethernet0', self.daemon.interfaces_cache)

    def test_interface_repopulates_missing_db_entry_when_unchanged(self):
        """
        Test that an unchanged interface entry is restored when missing from APPL_DB
        and skipped on subsequent unchanged syncs once present.
        """
        parsed_initial = self.daemon.parse_update(json.loads(json.dumps(self._json_short)))
        expected_eth0 = parsed_initial['eth0'].copy()
        self.daemon.sync(parsed_initial)

        table_key = TABLE_PREFIX + 'eth0'
        self.daemon.db_connector.delete(self.daemon.db_connector.APPL_DB, table_key)

        parsed_same = self.daemon.parse_update(json.loads(json.dumps(self._json_short)))
        self.daemon.sync(parsed_same)

        self.assertEqual(
            self.daemon.db_connector.get_all(self.daemon.db_connector.APPL_DB, table_key),
            expected_eth0
        )

        parsed_same_again = self.daemon.parse_update(json.loads(json.dumps(self._json_short)))
        with mock.patch.object(self.daemon.db_connector, 'hmset') as mock_hmset:
            self.daemon.sync(parsed_same_again)
            self.assertEqual(mock_hmset.call_count, 0)
