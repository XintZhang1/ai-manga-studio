"""Exercise Feishu delivery and author filtering without contacting a service."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from feishu_review_mcp import open_ledger,read_feedback,send_review
from review_listener import run as run_listener


class OfflineFeishu:
    account="offline";chat="test-chat"
    def __init__(self):
        self.mode="p2p";self.msgs={};self.files={};self.replies=[]
    def request(self,operation,method,path,**kwargs):
        if path.endswith("/files"):
            key="file"+str(len(self.files));self.files[key]=kwargs["files"]["file"][1].read()
            return {"file_key":key}
        if path.endswith("/messages"):
            body=kwargs["json"];key="message"+str(len(self.msgs))
            self.msgs[key]={"message_id":key,"chat_id":self.chat,"msg_type":"post","create_time":1000+len(self.msgs)*100,
                            "sender":{"sender_type":"app"},"body":{"content":body["content"]}}
            return self.msgs[key]
        if "/chats/" in path:return {"chat_mode":self.mode}
        raise AssertionError(path)
    def read_message(self,key):return self.msgs[key]
    def verify_video(self,k,file,sha):
        assert k in self.msgs and hashlib.sha256(self.files[file]).hexdigest()==sha
    def history(self,since):return iter(self.replies)


def replay():
    cases=[]
    def check(name,ok):
        if not ok:raise AssertionError(name)
        cases.append(name)
    with TemporaryDirectory(prefix="ai-manga-mcp-test-") as d:
        root=Path(d);clip=root/"fixture.mp4";clip.write_bytes(b'only-test-bytes')
        api=OfflineFeishu()
        with closing(open_ledger(root/"db")) as db:
            def send(resend=None):return send_review(api,db,root,"S1",clip,"样例",resend)
            first=send();again=send()
            check("常规重试只产生一条消息",first["message_id"]==again["message_id"] and again["status"]=="already_sent")
            explicit=send("explicit-user-request-1");retried=send("explicit-user-request-1")
            check("明确重发一次，重试仍指向同一新消息",len(api.msgs)==2 and explicit["message_id"]!=first["message_id"] and retried["message_id"]==explicit["message_id"])
            def msg(mid,sender,when,**fields):
                return {"message_id":mid,"chat_id":api.chat,"create_time":when,"msg_type":"text",
                        "sender":{"sender_type":"user","id":sender},"body":{"content":'{"text":"review"}'},**fields}
            api.replies=[
                msg("before","owner",1001),msg("human","owner",1101),msg("elsewhere","owner",1102,chat_id="other"),
                {**msg("bot","owner",1103),"sender":{"sender_type":"app"}},msg("deleted","owner",1104,deleted=True)]
            feedback=read_feedback(api,db,"S1",None)
            check("本人单聊意见绑定当前影片，排除旧消息、其他会话、机器人及撤回",[(v["message_id"],v["verified_reviewer"]) for v in feedback["feedback"]]==[("human",True)])
            api.mode="group"
            api.replies=[msg("owner","owner",1110,parent_id=explicit["message_id"]),msg("other","other",1110,parent_id=explicit["message_id"])]
            check("未指定本人时的群回复不能进入审片指令",read_feedback(api,db,"S1",None)["feedback"]==[])
            check("已指定本人群聊只收本人针对当前影片的回复",[m["message_id"] for m in read_feedback(api,db,"S1",None,"owner")["feedback"]]==["owner"])
        (root/"project.json").write_text('{"series_review":{"listener_enabled":false}}',"utf8")
        try:run_listener(root,root/"no-credential-file","not-started")
        except ValueError as exc:check("关闭监听在读取凭据和启动进程前生效","关闭监听" in str(exc))
        else:raise AssertionError("启动了已经关闭的监听")
    return {"status":"pass","cases":cases}


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--out",required=True,type=Path);args=parser.parse_args()
    report=replay();args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
    print(len(report["cases"]),"offline review cases passed")
