from rest_framework import serializers


class StrictFieldsMixin:
    """Reject unknown body fields and query parameters instead of ignoring them."""

    def to_internal_value(self, data):
        if hasattr(data, "keys"):
            unknown = set(data.keys()) - set(self.fields)
            if unknown:
                raise serializers.ValidationError(
                    {key: "Unknown field or parameter." for key in sorted(unknown)}
                )
        return super().to_internal_value(data)


class StrictSerializer(StrictFieldsMixin, serializers.Serializer):
    pass
