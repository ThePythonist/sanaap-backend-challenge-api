from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from drf_spectacular.utils import OpenApiResponse, extend_schema
from main.models import Profile
from main.serializers import ProfileSerializer


class ProfileView(APIView):
    @extend_schema(
        responses={
            200: ProfileSerializer,
            400: OpenApiResponse(description="Profile not found."),
        },
    )
    def get(self, request):
        try:
            profile = Profile.objects.get(user=request.user)
            serializer = ProfileSerializer(profile, context={'request': request})
            return Response(serializer.data, status=status.HTTP_200_OK)
        except Profile.DoesNotExist:
            return Response({"error": "Profile not found."}, status=status.HTTP_400_BAD_REQUEST)
