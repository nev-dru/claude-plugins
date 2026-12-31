"""Written by tools/gen_fields.py from saltmarsh/schema. Do not edit."""

FIELDS = {'route': {'code': {'required': True, 'type': 'string'},
           'distance_km': {'required': True, 'type': 'integer'},
           'from_stop': {'required': True, 'type': 'string'},
           'seasonal': {'required': False, 'type': 'boolean'},
           'to_stop': {'required': True, 'type': 'string'}},
 'stop': {'code': {'required': True, 'type': 'string'},
          'name': {'required': True, 'type': 'string'},
          'step_free': {'required': False, 'type': 'boolean'}},
 'vessel': {'car_deck': {'required': False, 'type': 'boolean'},
            'name': {'required': True, 'type': 'string'},
            'seats': {'required': True, 'type': 'integer'}}}
