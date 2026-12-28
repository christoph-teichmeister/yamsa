from django.urls import path

from apps.mcp import views

app_name = "mcp"
urlpatterns = [
    path("mcp", views.McpEndpointView.as_view(), name="endpoint"),
    path("mcp/tokens/", views.McpTokenView.as_view(), name="tokens"),
    path("mcp/tokens/<int:pk>/revoke/", views.McpTokenRevokeView.as_view(), name="token-revoke"),
]
