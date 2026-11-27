from django.db.models import Count
from rest_framework import generics

from patients.models import Patient
from patients.serializers import PatientDetailSerializer, PatientListSerializer


class PatientListView(generics.ListAPIView):
    # No pagination: explicitly out of scope for this task.
    serializer_class = PatientListSerializer
    queryset = Patient.objects.annotate(observation_count=Count("observations"))


class PatientDetailView(generics.RetrieveAPIView):
    # Unknown id -> 404 (handled by get_object_or_404 inside RetrieveAPIView).
    serializer_class = PatientDetailSerializer
    queryset = Patient.objects.prefetch_related("observations")
