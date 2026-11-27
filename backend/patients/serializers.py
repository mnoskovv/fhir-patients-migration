from rest_framework import serializers

from patients.models import Observation, Patient


class ObservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Observation
        fields = [
            "id",
            "fhir_id",
            "status",
            "code_system",
            "code",
            "display",
            "value_numeric",
            "value_text",
            "unit",
            "effective_at",
        ]


class PatientListSerializer(serializers.ModelSerializer):
    observation_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id",
            "fhir_id",
            "family_name",
            "given_name",
            "gender",
            "birth_date",
            "observation_count",
        ]


class PatientDetailSerializer(serializers.ModelSerializer):
    observations = ObservationSerializer(many=True, read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id",
            "fhir_id",
            "family_name",
            "given_name",
            "gender",
            "birth_date",
            "imported_at",
            "observations",
        ]
