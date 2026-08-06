# Care Flow — AWS 아키텍처 다이어그램 (완성 가정)

Phase 1~8 전부 완료됐다고 가정한 최종 아키텍처. GitHub, VS Code(Markdown Preview Mermaid Support 확장) 등에서 바로 렌더링된다.

```mermaid
flowchart TB
    kakao["💬 카카오톡 사용자"]
    browser["🌐 웹 사용자<br/>(의사/환자)"]

    subgraph frontend["Frontend Delivery"]
        cf["Amazon CloudFront<br/>(CDN + HTTPS)"]
        s3site["Amazon S3<br/>정적 웹사이트<br/>(doctor/patient.html, JS, CSS)"]
        cf -- OAC --> s3site
    end

    subgraph apilayer["API Layer"]
        apigw["Amazon API Gateway<br/>(HTTP API)"]
        cognitoAuth["Cognito Authorizer<br/>(JWT 검증)"]
        apigw --- cognitoAuth
    end

    subgraph compute["Compute"]
        subgraph lambdas["AWS Lambda ×5 (경량 라우트)"]
            l1["auth"]
            l2["patients"]
            l3["assignments"]
            l4["sessions"]
            l5["chat"]
        end
        ec2["Amazon EC2<br/>nginx + gunicorn + Flask<br/>(카카오 웹훅, mediapipe 영상분석)"]
    end

    subgraph dataai["Data & AI"]
        cognito["Amazon Cognito<br/>User Pool"]
        dynamo["Amazon DynamoDB<br/>8개 테이블"]
        bedrock["Amazon Bedrock<br/>Claude (Converse API)"]
        kb["Bedrock Knowledge Bases<br/>(RAG)"]
        vecstore["Vector Store<br/>OpenSearch Serverless / S3 Vectors"]
        s3docs["Amazon S3<br/>RAG 원본 문서"]
        s3video["Amazon S3<br/>운동 영상 저장"]

        bedrock --> kb
        kb --> vecstore
        vecstore --> s3docs
    end

    subgraph security["Security"]
        kms["AWS KMS<br/>고객관리형 키<br/>alias/careflow-patient-data"]
        iam["AWS IAM<br/>최소권한 역할<br/>(EC2 role, Lambda role)"]
    end

    browser -- HTTPS --> cf
    kakao -- 웹훅 --> apigw
    cf -.정적파일 로그인후 라우팅.-> apigw
    browser -- API 호출 --> apigw

    apigw -- 경량 API 라우트 --> lambdas
    apigw -- "HTTP Proxy(카카오/영상분석)" --> ec2

    lambdas --> cognito
    lambdas --> dynamo
    lambdas --> bedrock
    ec2 --> bedrock
    ec2 --> s3video

    kms -.암호화.-> dynamo
    kms -.암호화.-> s3video
    kms -.암호화.-> s3docs
    iam -.권한 부여.-> lambdas
    iam -.권한 부여.-> ec2

    classDef client fill:#f4f4f4,stroke:#666,color:#111
    classDef aws fill:#fff,stroke:#FF9900,color:#111
    classDef security fill:#fff3e0,stroke:#D45B07,color:#111
    class kakao,browser client
    class cf,s3site,apigw,cognitoAuth,l1,l2,l3,l4,l5,ec2,cognito,dynamo,bedrock,kb,vecstore,s3docs,s3video aws
    class kms,iam security
```

## 범례
- 실선: 요청/데이터 흐름
- 점선: 암호화 관계, IAM 권한 부여 관계
- `frontend`/`apilayer`/`compute`/`dataai`/`security` 5개 그룹으로 구성

## 파일 위치
- Mermaid 소스: 이 파일 (`docs/superpowers/architecture-diagram.md`)
- draw.io 편집용 XML: `docs/superpowers/architecture-diagram.drawio` — https://app.diagrams.net 에서 열어서 PNG/SVG로 export 가능
