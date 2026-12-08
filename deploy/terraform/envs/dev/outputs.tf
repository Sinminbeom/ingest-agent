output "deploy_role_arn" {
  description = "GitHub Actions 배포 역할 ARN (deploy-dev.yml의 DEV_ROLE)"
  value       = aws_iam_role.github_actions.arn
}
