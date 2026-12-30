def setup_workflow(client, headers):
    project=client.post('/api/projects',json={'title':'Engineering'},headers=headers).json()
    return client.post('/api/engineering/workflows',json={'project_id':project['id'],'title':'Reset','request':'Validate email; expire tokens'},headers=headers).json()

def test_workflow_plan_review_and_path_safety(client,auth_headers):
    w=setup_workflow(client,auth_headers); wid=w['id']
    planned=client.post(f'/api/engineering/workflows/{wid}/plan',headers=auth_headers)
    assert planned.status_code==200 and planned.json()['plan']['provider']=='rule_based_fallback'
    assert client.post(f'/api/engineering/workflows/{wid}/approve',headers=auth_headers).status_code==200
    bad=client.post(f'/api/engineering/workflows/{wid}/changes',json={'path':'../../secret','summary':'x','content':'x'},headers=auth_headers)
    assert bad.status_code==422
    good=client.post(f'/api/engineering/workflows/{wid}/changes',json={'path':'src/reset.py','summary':'add reset','content':'example'},headers=auth_headers)
    assert good.status_code==201
    change=good.json()['changes'][0]
    decided=client.post(f"/api/engineering/workflows/{wid}/changes/{change['id']}/approve",headers=auth_headers)
    assert decided.json()['changes'][0]['status']=='approved'

def test_workflow_and_memory_are_user_scoped(client,auth_headers,other_headers):
    w=setup_workflow(client,auth_headers)
    assert client.get(f"/api/engineering/workflows/{w['id']}",headers=other_headers).status_code==404
    assert client.get('/api/engineering/workflows',headers=other_headers).json()['total']==0
    project_id=w['project_id']
    memory=client.post('/api/engineering/memories',json={'project_id':project_id,'title':'Decision','content':'Use short TTL','category':'architecture'},headers=auth_headers)
    assert memory.status_code==201
    assert client.get(f'/api/engineering/memories?project_id={project_id}',headers=other_headers).status_code==404

def test_quality_check_does_not_claim_execution(client,auth_headers):
    w=setup_workflow(client,auth_headers)
    result=client.post(f"/api/engineering/workflows/{w['id']}/checks",headers=auth_headers).json()
    assert result['executed'] is False and result['status']=='unavailable'
