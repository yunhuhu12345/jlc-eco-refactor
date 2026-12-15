const session=@@SESSION@@;
budgetUI.reset(session.board,false);
if(!session.demo)budgetUI.connect(sendTask,session.marketReady,session.sources);
openDesk(session.board,sendTask,{bound:true,demo:session.demo,archive:session.archive,name:session.name});
