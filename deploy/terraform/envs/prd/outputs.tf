output "deploy_role_arn" {
  description = "GitHub Actions 배포 역할 ARN (deploy-prd.yml의 PRD_ROLE)"
  value       = aws_iam_role.github_actions.arn
}
