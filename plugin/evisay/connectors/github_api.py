"""Shared GitHub REST plumbing: one authenticated client, error rules that never leak the token, pagination."""
from evisay.vendors.github import GitHubAPI  # noqa: F401
